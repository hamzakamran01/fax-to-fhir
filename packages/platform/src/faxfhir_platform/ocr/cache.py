"""OCR cache keyed by page SHA-256, engine and engine version (ADR 0006).

The cache sits in object storage under :func:`faxfhir_core.storage_keys.ocr_key`.
A hit costs one GET; a miss runs the engine once and stores the JSON, so repeat
eval runs and retried stages never pay for OCR twice. A new engine version gets
new keys, so stale results are never served.

Social Security numbers are masked here (:mod:`faxfhir_core.masking`), the one place
every OCR result passes on its way to storage, the model and the validators.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any, Protocol

from faxfhir_core.masking import mask_ssn
from faxfhir_core.providers import ObjectStore, OCRPage, OCRProvider, OCRWord
from faxfhir_core.storage_keys import ocr_key
from faxfhir_platform.telemetry import record_ocr_page

SCHEMA_VERSION = 1


class VersionedOCR(OCRProvider, Protocol):
    """An OCR provider that can name its version before running (needed for the key)."""

    @property
    def version(self) -> str: ...


def page_to_json(page: OCRPage) -> bytes:
    body: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "engine": page.engine,
        "engine_version": page.engine_version,
        "words": [
            {"text": w.text, "confidence": w.confidence, "bbox": list(w.bbox)} for w in page.words
        ],
    }
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def page_from_json(data: bytes, *, page: int) -> OCRPage:
    body = json.loads(data)
    if body.get("schema") != SCHEMA_VERSION:
        raise ValueError("unsupported OCR cache schema")
    words = [
        OCRWord(
            text=str(w["text"]),
            confidence=float(w["confidence"]),
            bbox=(
                float(w["bbox"][0]),
                float(w["bbox"][1]),
                float(w["bbox"][2]),
                float(w["bbox"][3]),
            ),
        )
        for w in body["words"]
    ]
    return OCRPage(
        page=page,
        words=mask_ssn(words),  # again, for text stored before masking existed
        engine=str(body["engine"]),
        engine_version=str(body["engine_version"]),
    )


class CachedOCR:
    """Wraps a provider with a read-through cache. Itself an :class:`OCRProvider`."""

    def __init__(
        self, inner: VersionedOCR, store: ObjectStore, *, price_per_page: float = 0.0
    ) -> None:
        self._inner = inner
        self.store = store
        self.price_per_page = price_per_page
        """Engine cost of one page, reported to the stage usage meter on a miss."""
        self.name = inner.name
        self.hits = 0
        self.misses = 0

    def key_for(self, png: bytes) -> str:
        """Object key where this page's OCR is (or will be) cached."""
        return ocr_key(hashlib.sha256(png).hexdigest(), self._inner.name, self._inner.version)

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        key = self.key_for(png)
        if self.store.exists(key=key):
            self.hits += 1
            return page_from_json(self.store.get(key=key), page=page)
        self.misses += 1
        result = self._inner.recognize(page=page, png=png)
        result = replace(result, words=mask_ssn(result.words))
        record_ocr_page(cost_usd=self.price_per_page)
        self.store.put(key=key, data=page_to_json(result), content_type="application/json")
        return result
