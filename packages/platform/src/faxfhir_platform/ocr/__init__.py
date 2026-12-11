"""OCR adapters for :class:`faxfhir_core.providers.OCRProvider`.

``FAXFHIR_OCR_PROVIDER`` selects the engine: ``local`` (Tesseract, the default)
or ``textract``. Every provider built here is wrapped in the page-hash cache.

``FAXFHIR_OCR_PRICE_PER_PAGE`` sets the cost of one engine run for cost per
referral (F12): 0 for local Tesseract, the Textract list price for text
detection otherwise. Cache hits cost nothing.
"""

from __future__ import annotations

from collections.abc import Mapping

from faxfhir_core.providers import ObjectStore
from faxfhir_platform.ocr.cache import CachedOCR, VersionedOCR
from faxfhir_platform.ocr.tesseract import TesseractOCR, TesseractSettings
from faxfhir_platform.ocr.textract import TextractOCR

__all__ = ["CachedOCR", "TesseractOCR", "TesseractSettings", "TextractOCR", "build_ocr_provider"]

PROVIDERS = ("local", "textract")
DEFAULT_PRICE_PER_PAGE = {"local": 0.0, "textract": 0.0015}
"""USD per page. Textract DetectDocumentText list price; override when it changes."""


def build_ocr_provider(env: Mapping[str, str], store: ObjectStore) -> CachedOCR:
    """Build the configured provider, wrapped in the cache. Unknown names fail fast."""
    choice = env.get("FAXFHIR_OCR_PROVIDER", "local").strip().lower() or "local"
    inner: VersionedOCR
    if choice == "local":
        inner = TesseractOCR(TesseractSettings(language=env.get("FAXFHIR_OCR_LANGUAGE", "eng")))
    elif choice == "textract":
        inner = TextractOCR(region_name=env.get("AWS_REGION") or None)
    else:
        raise ValueError(f"FAXFHIR_OCR_PROVIDER must be one of {PROVIDERS}")
    price = float(env.get("FAXFHIR_OCR_PRICE_PER_PAGE") or DEFAULT_PRICE_PER_PAGE[choice])
    return CachedOCR(inner, store, price_per_page=price)
