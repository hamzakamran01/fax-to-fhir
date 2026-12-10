# Sample faxes

Three synthetic referral faxes for trying the stack without generating the dataset. All patients, providers, numbers and addresses are fictional (Synthea patients, rendered by `faxfhir-eval dataset`). They come from the `dev` split of the dataset as it was before [ADR 0025](../../docs/adr/0025-dataset-rebuilt-with-pinned-synthea.md) and are not part of the current one.

| File                         | Layout                             | Old document id        |
| ---------------------------- | ---------------------------------- | ---------------------- |
| `boxed-form.pdf`             | Clean boxed referral form          | `doc-42-clean-0000`    |
| `referral-letter.pdf`        | Clean referral letter              | `doc-42-clean-0019`    |
| `degraded-checkbox-form.pdf` | Checkbox form with fax-style noise | `doc-42-degraded-0040` |

Send one to the running stack:

```bash
uv run faxfhir-fax-sim samples/faxes/boxed-form.pdf
```

`faxfhir-fax-sim` signs the webhook with `FAXFHIR_WEBHOOK_SECRETS` from your shell (see `infra/.env`). The full 340-document dataset is built with `just data-build` ([docs/EVALS.md](../../docs/EVALS.md)).
