# Demo

The demo uses synthetic data only. The recording and the final script are PLAN 4.6.

## 3-minute walkthrough script (draft)

| Time         | Show                                                                                                                                                      | Say                                                                                             |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| 0:00 to 0:20 | Title, a stack of fax pages                                                                                                                               | Clinics still receive most referrals by fax and re-type them by hand.                           |
| 0:20 to 1:20 | Send a degraded, partly handwritten fax through the simulator. Classification, evidence highlights, an NPI validation catch, a duplicate-patient warning. | The AI drafts; every field shows where on the page it came from.                                |
| 1:20 to 2:00 | Approve. Open Medplum: Patient, ServiceRequest, DocumentReference, Provenance.                                                                            | One approval writes one FHIR transaction, with provenance naming the pipeline and the approver. |
| 2:00 to 2:30 | Kill the worker mid-write, restart, show no duplicates. Flip the kill switch.                                                                             | Exactly-once writes, and a global stop.                                                         |
| 2:30 to 3:00 | Eval report by tier.                                                                                                                                      | Measured on a held-out synthetic set; on your documents we would measure first.                 |

## Demo steps

Locally:

1. `just up`, then `just medplum-bootstrap`
2. Demo staff: `FAXFHIR_DEMO_PASSWORD=<16+ characters> just demo-staff` (a coordinator and a supervisor)
3. Send synthetic faxes: `uv run faxfhir-fax-sim data/docs/42/degraded/<file>` (needs `FAXFHIR_WEBHOOK_SECRETS`)
4. Review app: http://localhost:3100, Medplum admin: http://localhost:3000

Public demo: see [DEPLOY.md](DEPLOY.md) (`just demo-init`, then `just demo-seed`).

## Recording checklist

- [ ] Synthetic banner visible in every shot
- [ ] No real names, emails or tokens on screen
- [ ] Browser profile clean (no bookmarks or autofill)
