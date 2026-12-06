# Security policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub: **Security > Report a vulnerability** on this repository (private vulnerability reporting). Do not open a public issue.

Include the affected component, steps to reproduce and impact. You will get an acknowledgement within 7 days.

## Scope and posture

FaxToFHIR is a reference implementation built and tested on **synthetic data only**. It is a HIPAA-aware architecture, not a HIPAA compliant product, and it is not intended to process real protected health information without a full compliance program, BAAs and a security review.

Never include real patient data in a report.

The security design (PHI handling, RBAC, audit chain, threat model) is documented in [docs/SECURITY.md](docs/SECURITY.md).

## Supported versions

Only the latest release on `main` receives fixes.
