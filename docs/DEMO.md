# Demo

The demo uses synthetic data only. The silent walkthrough is scripted (PLAN 6.6); the voice-over is recorded over it by the owner.

## Scripted walkthrough

`just demo-walkthrough [document-id]` ([apps/demo](../apps/demo/README.md)) drives the review app and saves numbered screenshots and a captioned silent video (`apps/demo/demo-output/`). Each beat below is one of its steps.

| Time         | Show (script step)                                                                              | Say                                                                                                 |
| ------------ | ----------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| 0:00 to 0:20 | Review queue: priority, SLA, the reason each referral needs a person (`queue`)                  | Clinics still receive most referrals by fax and re-type them by hand.                               |
| 0:20 to 0:50 | A referral: the attention banner, flagged fields, confidence (`review`)                         | The pipeline drafts the referral; anything uncertain is flagged, never silently accepted.           |
| 0:50 to 1:15 | Click a field: its box on the page (`evidence`)                                                 | Every value shows where on the page it came from.                                                   |
| 1:15 to 1:40 | Correct a field the OCR missed (`corrected`)                                                    | The coordinator fixes it from the page; the original reading stays visible and the edit is audited. |
| 1:40 to 2:10 | Approve dialog, then the write tracker reaching Written (`approve`, `written`)                  | One approval writes one FHIR transaction with Provenance naming the approver, exactly once.         |
| 2:10 to 2:35 | Operations as supervisor: kill switch, failed writes, stuck documents and Replay (`operations`) | A global stop for writes, and a way back for anything a provider outage left behind.                |
| 2:35 to 3:00 | Dashboard (`dashboard`), then the eval report by tier                                           | Measured on a synthetic set, baseline first; on your documents we would measure first.              |

With a model key the same script shows the model's drafts; without one it shows the offline rules baseline, and the narration should say so.

## Demo steps

Locally:

1. `just up`, then `just medplum-bootstrap`
2. Demo staff: `FAXFHIR_DEMO_PASSWORD=<16+ characters> just demo-staff` (a coordinator and a supervisor)
3. Send synthetic faxes: `uv run faxfhir-fax-sim samples/faxes/*.pdf` (needs `FAXFHIR_WEBHOOK_SECRETS`), or any file from the generated dataset
4. Review app: http://localhost:3100, Medplum admin: http://localhost:3000
5. Optional: `FAXFHIR_DEMO_PASSWORD=... just demo-walkthrough` for the scripted run. It approves and writes the referral it opens; set `FAXFHIR_DEMO_FIX` to values that are really on that fax.

Public demo: see [DEPLOY.md](DEPLOY.md) (`just demo-init`, then `just demo-seed`).

## Recording checklist

- [ ] Synthetic banner visible in every shot
- [ ] No real names, emails or tokens on screen
- [ ] Browser profile clean (no bookmarks or autofill)
