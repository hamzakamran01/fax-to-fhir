# Scripted demo walkthrough

`walkthrough.mjs` drives the running review app through the demo path and saves numbered screenshots and a silent video with captions (PLAN 6.6):

1. Review queue
2. A referral with the reason it needs a person
3. Evidence: a field and the box on the page it came from
4. A coordinator corrects a field the OCR missed
5. The approval dialog: what will be written
6. Written to the EHR, exactly once
7. Operations (supervisor): kill switch, failed writes, stuck documents
8. Dashboard (supervisor)

Synthetic data only. With the stack up and demo staff created (see [DEMO.md](../../docs/DEMO.md)):

```bash
FAXFHIR_DEMO_PASSWORD=<demo staff password> just demo-walkthrough [document-id]
```

Output goes to `apps/demo/demo-output/` (gitignored). Settings are environment variables, listed at the top of the script. The script approves and writes the document it opens, so run it on a referral you are happy to write.
