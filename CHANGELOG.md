# Changelog

Notable changes, newest first. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow [semantic versioning](https://semver.org/); before 1.0 any version may change the API, the database schema or the settings.

Synthetic data only. Nothing here has been used with real patients.

## [0.1.0] - 2026-12-21

First tagged version. A faxed referral goes in, a person checks it against the page, and an approved record is written to a FHIR R4 server exactly once.

### What works

- **Ingest:** signed fax and email webhooks, staff upload, duplicates recognized by checksum.
- **Pipeline:** page preparation, classification and splitting of packets, extraction with the page and position of every value, validation, urgency and routing, patient matching.
- **Review app:** queue, evidence next to the page, edit, approve, reject, reassign, missing-information letters, prior authorization, patient confirmation by SMS, dashboard.
- **Write-back:** one FHIR transaction per approval to Medplum or HAPI FHIR, with Provenance, an append-only audit log and a kill switch.
- **MCP server:** staff tools for agents. The one tool that writes needs an approval token bound to the content.
- **Offline mode:** a rules baseline runs the whole pipeline without a key.

### Measured

On 138 held-out synthetic documents with `gpt-6-luna` ([report](evals/reports/release-2/README.md)):

| Measure                             | Target | Result |
| ----------------------------------- | ------ | ------ |
| Critical fields correct             | 95%    | 92.8%  |
| Documents with zero critical errors | 85%    | 78.3%  |
| Page classification                 | 97%    | 100%   |
| Patient-match precision             | 98%    | 100%   |

The first two miss their target. Seven wrong critical values were shown without a highlight, which is why a person checks every field.

### Protections

- Social security numbers are masked before text is stored or sent to a model.
- Working copies of finished faxes are deleted after a set number of days. Off until you set it.
- An address whose webhook calls keep being rejected is refused for a while.
- Every write needs a person. Model output never triggers one.

### Known limits

- Handwriting and heavily degraded faxes hold 51 of the 59 critical errors.
- No screen reader test by a person yet.
- Not for real patient data: no vendor agreements, no high availability, no backup schedule.

[0.1.0]: https://github.com/hamzakamran01/fax-to-fhir/releases/tag/v0.1.0
