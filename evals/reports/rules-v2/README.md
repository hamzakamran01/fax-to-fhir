# Report `rules-v2`: the offline rules baseline, garbled headers fixed

Same setup and caveats as [`rules-v1`](../rules-v1/README.md) (Tesseract OCR, no model, Synthea build `0857400`, 110 of 140 held-out documents). The one change: multi-word form headers in capitals now match with one OCR error ("CIRST NAME", "DATEL OF BIRTH"), so they are no longer read as values. Tuned on `dev` only.

| Split      | Documents | Critical fields exact | Zero critical errors | Classification | Split | Silent critical errors |
| ---------- | --------- | --------------------- | -------------------- | -------------- | ----- | ---------------------- |
| `dev`      | 160       | 79.6% (v1 78.3%)      | 50.0% (v1 47.5%)     | 100%           | 98.8% | 0                      |
| `held_out` | 110       | 76.5% (v1 76.2%)      | 46.4% (v1 45.5%)     | 98.1%          | 97.3% | 0                      |
