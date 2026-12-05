# Demo

Placeholder until Phase 4. The demo uses synthetic data only.

## 3-minute walkthrough script (draft)

| Time         | Show                                                                                                                                                      | Say                                                                                             |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| 0:00 to 0:20 | Title, a stack of fax pages                                                                                                                               | Clinics still receive most referrals by fax and re-type them by hand.                           |
| 0:20 to 1:20 | Send a degraded, partly handwritten fax through the simulator. Classification, evidence highlights, an NPI validation catch, a duplicate-patient warning. | The AI drafts; every field shows where on the page it came from.                                |
| 1:20 to 2:00 | Approve. Open Medplum: Patient, ServiceRequest, DocumentReference, Provenance.                                                                            | One approval writes one FHIR transaction, with provenance naming the pipeline and the approver. |
| 2:00 to 2:30 | Kill the worker mid-write, restart, show no duplicates. Flip the kill switch.                                                                             | Exactly-once writes, and a global stop.                                                         |
| 2:30 to 3:00 | Eval report by tier.                                                                                                                                      | Measured on a held-out synthetic set; on your documents we would measure first.                 |

## Demo steps (to fill in Phase 3 and 4)

1. `just up`
2. Seed synthetic data: `just data-gen` (Phase 1)
3. Open the review app: http://localhost:3100
4. Open Medplum admin: http://localhost:3000
5. Send a sample fax: (simulator command, Phase 1)

## Recording checklist

- [ ] Synthetic banner visible in every shot
- [ ] No real names, emails or tokens on screen
- [ ] Browser profile clean (no bookmarks or autofill)
