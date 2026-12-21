# Runbook

How to run, check and recover a FaxToFHIR stack. Local commands assume the repository root and `just up`. On the demo VM, use the `demo-*` recipes and add `-f infra/docker-compose.demo.yml` to raw compose commands ([DEPLOY.md](DEPLOY.md)). Synthetic data only.

Rules that hold during every procedure below:

- Never paste field values, OCR text or fax content into tickets, chat or commit messages. Use document ids, job ids and states.
- Never edit `audit_events` or the outbox tables by hand. Every recovery path here goes through an API route or a CLI that writes an audit event.
- When in doubt about EHR writes, pause them first (kill switch), then investigate.

## 1. Daily checks

| Check               | How                                                        | Healthy                                    |
| ------------------- | ---------------------------------------------------------- | ------------------------------------------ |
| Every service is up | `just ps`, then `just health`                              | All `healthy`; every probe `OK`            |
| Pipeline is moving  | Dashboard page (supervisor), or `GET /v1/metrics/pipeline` | Stage latency p95 stable, no growing queue |
| No failed writes    | Write operations page, or `GET /v1/writes/failed`          | Empty list                                 |
| Audit chain intact  | `faxfhir-db verify-audit` in the api container (section 6) | `audit chain intact: N events`             |
| Urgent backlog      | Queue page, urgent filter; dashboard "Urgent backlog" tile | Zero items past their SLA                  |

## 2. Start, stop, upgrade

| Task                         | Command                                                                            |
| ---------------------------- | ---------------------------------------------------------------------------------- |
| Start (or rebuild and start) | `just up` (waits for every health check; safe to rerun)                            |
| First start only             | `just medplum-bootstrap` (project, clients, access policies; idempotent)           |
| Stop, keep data              | `just down`                                                                        |
| Logs of one service          | `just logs api` (or `worker`, `web`, `mcp`, `medplum-server`)                      |
| Apply database migrations    | Automatic on api start; manually: `docker compose ... exec api faxfhir-db upgrade` |
| Current migration            | `docker compose ... exec api faxfhir-db current`                                   |
| Upgrade the demo             | `git pull && just demo-init`                                                       |

Migrations are forward only and run inside one transaction each. Take a backup (section 7) before upgrading a stack you care about.

## 3. Kill switch: stop EHR writes now

Use it when writes look wrong (wrong patient, malformed bundles, an EHR incident) or before any EHR maintenance.

1. Sign in as a supervisor, open **Write operations**, switch **Pause writes** on. API equivalent: `PUT /v1/writes/paused` with `{"paused": true}`.
2. Within about a second the relays stop claiming new writes. A write already sent completes; its retry would be idempotent anyway.
3. Approvals keep working and queue up as `pending` outbox rows. Nothing is lost.
4. To resume, switch it off. Held writes go out in approval order and keep their attempt counts.

The switch fails closed: if the flag cannot be read, writes stay paused. Every change is an audit event naming the supervisor.

## 4. Failed writes

A write that exhausts its retries moves the document to `WRITE_FAILED`. Only the error class is stored (`last_error`), never the message.

| `last_error`           | Meaning                                                                                                            | Action                                                                                                                                                                                                                                |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `FHIRUnavailableError` | Transport error, timeout, 409 conflict, 429 or 5xx: the EHR was down, overloaded or busy with an overlapping write | Check `medplum-server` health and logs; retry once it is healthy                                                                                                                                                                      |
| `FHIRAuthError`        | The writer's client credentials were refused                                                                       | Rerun `just medplum-bootstrap` (it repairs clients and policies), restart the worker, then retry                                                                                                                                      |
| `FHIRError`            | The EHR refused the bundle (4xx), for example a validation error                                                   | Do not retry blindly. Open an issue with the document id and bundle version; reject the document with reason if it cannot be fixed. A 412 means a conditional create matched several resources: merge the duplicates in the EHR first |

To retry: **Write operations** page, **Retry** on the row (supervisor), or `POST /v1/documents/{id}/retry-write`. The retry reuses the approval's idempotency key and conditional creates, so a write that actually landed creates nothing new.

### Switching the write target

`FAXFHIR_FHIR_TARGET` in `infra/.env` picks the FHIR server for patient search and writes: `medplum` (default) or `hapi` ([ADR 0020](adr/0020-hapi-fhir-second-write-target.md)). Pause writes first, wait until **Write operations** shows no write in flight, change the value, `just up`, then resume. Writes already recorded keep the server they went to (`fhir_writes.fhir_server`). For HAPI: `just hapi-up` first; `just test-hapi` checks the write contract against it.

### Patient confirmation texts

Texts are sent at most once ([ADR 0022](adr/0022-patient-confirmation-at-most-once.md)); they are never retried when the outcome is unclear. In the Confirm tab:

| Badge          | Meaning                                                                                   | Action                                                                                                                             |
| -------------- | ----------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| Queued         | Waiting for the worker, or no SMS provider is configured, or writes are paused            | Check `FAXFHIR_SMS_PROVIDER` on the worker and the kill switch                                                                     |
| Check delivery | Timeout, provider 5xx or 429, or the worker stopped mid-send: it may or may not have gone | Find the message in the Twilio console (search by time and the last four digits), then **It was delivered** or **It was not sent** |
| Not sent       | The provider refused it (invalid number, unsubscribed, bad credentials)                   | Fix credentials if it is `Twilio20003`; otherwise call the patient. A new text can be approved once the old one is not sent        |
| Wrong number   | The patient replied NO or WRONG                                                           | Call the referring office for the right number                                                                                     |
| Opted out      | The patient replied STOP                                                                  | Never text that number again (the app blocks it); call instead                                                                     |

The kill switch also holds queued texts. Replies need `FAXFHIR_SMS_WEBHOOK_URL` and `TWILIO_AUTH_TOKEN` on the api, and the same URL set as the number's messaging webhook in Twilio.

## 5. Stuck and dead-lettered documents

### Jobs that keep failing

Each pipeline stage runs as a job with bounded attempts and backoff. A job whose worker crashes is reclaimed after its 5-minute lease; a reclaim counts as an attempt. Inspect the queue (read-only):

```sh
docker compose -f infra/docker-compose.yml --env-file infra/.env exec app-postgres \
  psql -U faxfhir -d faxfhir -c "select stage, state, count(*) from jobs group by 1, 2 order by 1, 2"
```

Retrying rows by hand is not supported: fix the cause (provider key, quota, a bug) and the scheduled retries pick the work up.

### Dead-lettered documents

A job that exhausts its attempts ends `dead`. If its document was in `RECEIVED` to `EXTRACTED` it moves to `DEAD_LETTER`; a dead `match` or `route` job leaves it in `VALIDATED`. Either way nothing moves it on, and sending the same file again is deduplicated by its SHA-256.

**Replay (supervisor).** Fix the cause first (provider key, quota, outage, a bad deploy). Then open **Write operations**: the **Stuck in the pipeline** card lists each document with the failed stage, when it failed, its attempts and the error class. **Replay** runs the failed stage again (`POST /v1/documents/{id}/replay`, permission `pipeline:replay`). In one transaction it returns a dead-lettered document to the state it left (read from the audit event that dead-lettered it), requeues the dead job with fresh attempts and records `pipeline.replay_requested` with your name. The result still goes through review; a replay can never reach a write. A second replay is refused (`not_dead`), and a document a reviewer already owns is refused (`not_replayable`).

The same list from SQL, read-only:

```sh
... exec app-postgres psql -U faxfhir -d faxfhir -c \
  "select d.id, d.state, j.stage, j.attempts, j.last_error, j.finished_at
     from jobs j join inbound_documents d on d.id = j.document_id
    where j.state = 'dead' order by j.finished_at desc limit 50"
```

If the replay fails again, the document is listed again: look at the error class and the worker logs before replaying a second time.

### Documents waiting on a provider

Without `OPENAI_API_KEY` (or another configured LLM provider) documents stop after page preparation and wait in `PREPARED`. Set the key in `infra/.env` and `just up`; the queued classify jobs then run.

## 6. Audit chain

```sh
docker compose -f infra/docker-compose.yml --env-file infra/.env exec api faxfhir-db verify-audit
```

- `audit chain intact: N events`: nothing to do.
- `audit chain BROKEN at seq S`: treat as a security incident (section 9). Do not write to the database. Take a backup of the volume as evidence, then compare rows around `seq S` with the last good backup.

The table is insert-only: triggers reject UPDATE, DELETE and TRUNCATE, so a break means someone bypassed the triggers with superuser rights or restored a partial backup.

## 7. Backup and restore

The demo has no backup schedule. For a stack you care about:

| What             | Backup                                                                                                                         |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| App Postgres     | `... exec app-postgres pg_dump -U faxfhir -Fc faxfhir > faxfhir-$(date +%F).dump`                                              |
| Medplum Postgres | `... exec medplum-postgres pg_dump -U medplum -Fc medplum > medplum-$(date +%F).dump`                                          |
| Object storage   | Stop `s3`, copy the `s3-data` volume, start it again. Or `aws s3 sync` against the SeaweedFS endpoint with the app credentials |
| Configuration    | `infra/.env*` files, kept in your secret store, never in git                                                                   |

Restore order: stop the stack (`just down`), restore both databases with `pg_restore --clean --if-exists --exit-on-error`, restore the object store volume, `just up`, then `faxfhir-db verify-audit`. Restore app Postgres and Medplum from the same point in time; otherwise an outbox row may point at resources that no longer exist (the retry recreates them through conditional creates).

Rehearse it with `just drill`. It runs synthetic faxes through real workers in throwaway containers, takes the two backups of this app, deletes everything, restores into new containers and compares every row and every file. It does not cover the Medplum database or your own backup schedule.

## 8. Staff access

| Task                 | Command                                                             |
| -------------------- | ------------------------------------------------------------------- |
| List staff and roles | `just staff list`                                                   |
| Grant a role         | `just staff grant <practitioner-id> coordinator\|supervisor\|admin` |
| Revoke at once       | `just staff revoke <practitioner-id>`                               |

Role changes are audited and apply on the next API request. A revoked person's web session ends at its next API call. To sign everyone out, rotate `FAXFHIR_WEB_SESSION_SECRET` in `infra/.env.web` and restart `web`.

## 9. Security incidents

### Suspected PHI in logs or traces

1. Stop the log shipper or OTLP exporter if one is configured; keep local logs for the investigation.
2. Find the source: the log line's `logger` and event name. Logs carry only allow-listed keys, so a leak means a new key was allow-listed or a message embeds a value.
3. Fix it with a test: add a canary value for that path to the log canary test so CI fails if it ever comes back.
4. Delete the affected log files and trace data in every sink; record what was exposed and where in the incident notes (ids only).

### Leaked secret

| Secret                                   | Rotate                                                                                      |
| ---------------------------------------- | ------------------------------------------------------------------------------------------- |
| Webhook HMAC (`FAXFHIR_WEBHOOK_SECRETS`) | Add the new secret first (comma-separated list), switch the sender, then remove the old one |
| Medplum client secrets                   | Reset in the Medplum admin UI, rerun `just medplum-bootstrap`, restart worker, api and mcp  |
| Web session key                          | Replace in `infra/.env.web`, restart `web` (signs everyone out)                             |
| MCP approval key                         | Replace in `infra/.env.mcp`, restart `mcp` (pending approval tokens become invalid)         |
| Model provider key                       | Revoke at the provider, replace in `infra/.env`, `just up`                                  |

If a secret reached git, rotating it is mandatory; rewriting history is not enough.

### Suspicious approvals

Pause writes (section 3), revoke the account (section 8), then review the audit events for that Practitioner. Each approval in the EHR carries a Provenance naming the approver, so affected resources can be found with a Provenance search by agent.

## 10. Reference

| Port | Service                   |
| ---- | ------------------------- |
| 3100 | Review app                |
| 8000 | API (`/docs` for OpenAPI) |
| 8001 | Worker health             |
| 8010 | MCP server                |
| 3000 | Medplum admin UI          |
| 8103 | Medplum FHIR API          |
| 5433 | App Postgres              |
| 8333 | Object storage (S3 API)   |

Related: [THREAT_MODEL.md](THREAT_MODEL.md), [SECURITY.md](SECURITY.md), [DEPLOY.md](DEPLOY.md), [ARCHITECTURE.md](ARCHITECTURE.md).
