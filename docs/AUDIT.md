# Project audit, 2026-12-21

A critical review of the whole repository at commit `2088d66`: what the documents promise, what the code does, and what the numbers show. Method: every security and privacy claim was searched for in the code, dependencies were scanned, unit tests were run with coverage, and the pipeline was run on all 202 development documents (rules, free) and 80 of them with the model. Held-out documents were not read.

**Status:** the findings below are as found. All are closed except F5 (accuracy, still below target) and the parts that need the owner: Dependabot alerts (F8), topics and a public demo (F11).

The work that follows from it is Phase 8 in [PLAN.md](PLAN.md#phase-8-keep-every-promise-audit-of-2026-12-21).

## Verdict

The engineering around the model is strong: exactly-once writes proven by crash tests, a human approval on every write, a hash-chained audit log, honest reports. Two things are not good enough:

1. **Some documents promised protections that do not exist.** For a project about trust this is the worst kind of defect, so it comes first.
2. **Accuracy on held-out documents is below target** (92.0% against 95%), and the fixes made since then are proven on development documents only.

## Scorecard

| Area                      | Grade | Why                                                                                                                 |
| ------------------------- | ----- | ------------------------------------------------------------------------------------------------------------------- |
| Write safety              | A     | Approval snapshot, conditional creates, 150 forced kills against a live server with 0 duplicates, kill switch       |
| Evaluation method         | A-    | Committed splits and checksums, replay gate in CI, misses published. Small samples per tier                         |
| Core design and code      | A-    | Pure domain package, strict types, no TODO markers, no known vulnerable dependency (pip-audit, pnpm audit)          |
| Privacy promises          | D     | SSN masking and retention are documented and not built (F1, F2)                                                     |
| Accuracy                  | C+    | 92.0% of critical fields on held-out, 5 silent errors in 110 documents. Development looks better, not yet confirmed |
| Robustness of the worker  | B-    | Fencing works, but long jobs lose their lease (F3) and one weak page stops a whole fax (F4)                         |
| Accessibility             | C     | WCAG 2.1 AA is claimed, only colour contrast was considered, nothing measures it (F6)                               |
| Tests                     | B     | 358 core tests in 3 seconds, integration tests with Postgres in CI. No browser test in CI, no coverage floor        |
| Supply chain              | B-    | Secret scan and push protection are on. Actions use movable tags, no code scanning, Dependabot alerts off (F8)      |
| Operations                | B-    | Runbook, replay, audit check. Backup and restore never rehearsed, one worker measured, no rate limit (F7, F10)      |
| Release and first contact | C+    | Good README and quick start. No release, no tag, no topics, no public demo (F11)                                    |

## Findings

Severity: **high** breaks a promise or loses work, **medium** weakens the product, **low** is polish.

| Id  | Severity | Finding                                                                                                                                                                                                                                        | Evidence                                                                        |
| --- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| F1  | high     | **SSNs are not masked.** Three documents say they are masked in stored OCR text. No code does it, and the same text goes to the model provider                                                                                                 | `ocr/cache.py` stores words as read; no match for SSN in any package            |
| F2  | high     | **Nothing is ever deleted.** Retention is described as configurable with a 30-day default. There is no setting and the storage adapter cannot delete                                                                                           | `storage.py` has put, get and exists only                                       |
| F3  | high     | **Long jobs run twice.** A job has a 5-minute lease and `heartbeat()` is never called. A slow provider on a long packet passes 5 minutes: a second worker starts the same paid calls, and after the last attempt the document is dead-lettered | `queue.py`; model timeout is 120 s with 2 retries per call, up to 30 pages      |
| F4  | high     | **One weak page stops the whole fax.** If any page has a low image score, no page is read and staff get no draft. A slightly dark but clearly readable phone photo was refused this way                                                        | `stages/prepare.py`; development document `real_world_capture-0031`, score 0.32 |
| F5  | high     | **Accuracy below target.** 42 of 52 held-out critical errors are in heavily degraded or handwritten documents. Fixes 7.6 to 7.10 are measured on development only                                                                              | [release-1](../evals/reports/release-1/README.md)                               |
| F6  | medium   | **Accessibility is claimed, not tested.** No automated or screen reader check has been run                                                                                                                                                     | PROGRESS says so; README claims WCAG 2.1 AA                                     |
| F7  | medium   | **No rate limit** on webhook and sign-in routes (known as R6)                                                                                                                                                                                  | [THREAT_MODEL.md](THREAT_MODEL.md)                                              |
| F8  | medium   | **Supply chain gaps.** Actions are pinned to tags that can move, no static security scan, Dependabot alerts are off in the repository settings                                                                                                 | `ci.yml`, GitHub API                                                            |
| F9  | medium   | **Imprecise sentences.** "Only the pages a field needs" are sent: in fact all pages of the referral are. The say/never-say table offers "95%+ on our held-out set", which was not reached                                                      | [SECURITY.md](SECURITY.md) sections 1 and 7                                     |
| F10 | medium   | **Backup and restore were never rehearsed**, and throughput was only measured with one worker                                                                                                                                                  | [RUNBOOK.md](RUNBOOK.md) section 7, README                                      |
| F11 | low      | No release, tag or changelog; no topics on the repository; no public demo                                                                                                                                                                      | GitHub                                                                          |
| F12 | low      | Diagnosis codes have the same look-alike problem as member IDs (`148.91` for `I48.91`). The code set could decide them, as ADR 0028 does for IDs                                                                                               | Development document `real_world_capture-0008`                                  |
| F13 | low      | Unit tests alone cover 63% of the Python code; the database modules are covered by integration tests, and nobody sees the combined number                                                                                                      | `pytest --cov`                                                                  |

## What the new test documents showed

First model results on kinds of input that were never tested before today. Development documents only, `gpt-6-luna`:

| Kind                                | Documents | Critical fields correct | No critical error | Silent critical errors |
| ----------------------------------- | --------- | ----------------------- | ----------------- | ---------------------- |
| Phone captures on real paper        | 24        | 95.8%                   | 95.8%             | 0                      |
| Heavily degraded faxes              | 10        | 90.0%                   | 80.0%             | 0                      |
| Real handwriting, rules of 7.6, 7.8 | 18        | 87.0%                   | 38.9%             | 0                      |

All six critical misses on phone captures are the one photo of F4 that was never read. The rules of 7.6 to 7.10 were chosen on some of these documents, so the numbers flatter us. The next held-out run (7.11) is the fair one.

## What is deliberately not in the plan

- **More features** (eligibility, more integrations). They add surface before the existing promises are kept.
- **Local models.** Deferred by the owner.
- **Prompt changes.** The errors left are mostly unreadable characters, which a prompt cannot fix.
