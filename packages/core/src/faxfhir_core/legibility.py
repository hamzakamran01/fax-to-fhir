"""Can anyone read this page? Judged from the OCR words, after the image checks.

The image quality score looks at sharpness, contrast and resolution. Heavy fax
noise is sharp and high-contrast, so a page covered in black bands can score 1.0.
What gives it away is that OCR finds few words it is sure of. The measure is the
share of words read with at least ``legible_word_confidence``; a page below
``legible_share_min`` should be faxed again.

On the development documents, pages from which the model could read nothing scored
0.00 to 0.24 and readable faxes scored 0.41 or more, handwriting fonts included.
Real handwriting may score lower, so the flag only asks a person to look; the
document is still extracted.
"""

from __future__ import annotations

from faxfhir_core.config import Thresholds, load_thresholds
from faxfhir_core.providers import OCRPage


def legible_share(page: OCRPage, cfg: Thresholds | None = None) -> float:
    """Share of the page's words OCR is sure of, 0.0 when it found no words."""
    quality = (cfg or load_thresholds()).page_quality
    words = [w for w in page.words if any(c.isalnum() for c in w.text)]
    if not words:
        return 0.0
    # Single characters are mostly speckle that happens to look like a letter.
    sure = [w for w in words if len(w.text) > 1 and w.confidence >= quality.legible_word_confidence]
    return round(len(sure) / len(words), 4)


def is_legible(page: OCRPage, cfg: Thresholds | None = None) -> bool:
    config = cfg or load_thresholds()
    return legible_share(page, config) >= config.page_quality.legible_share_min
