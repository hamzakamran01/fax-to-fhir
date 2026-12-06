"""AWS Textract OCR adapter (docs/adr/0006-ocr-textract-with-local-fallback.md).

One page image per call with ``DetectDocumentText``: synchronous, handles
handwriting, and returns WORD blocks with normalized geometry. The boto3 client
is injected so tests run against recorded responses with botocore's Stubber and
CI never reaches AWS. Forms and tables (``AnalyzeDocument``) are not needed
while extraction reads words; switching later only changes this module.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from faxfhir_core.providers import OCRPage, OCRWord

ENGINE = "textract"
API_VERSION = "detect-2018-06-27"
"""Cache version token: the Textract API version plus the operation used."""


def words_from_blocks(blocks: Sequence[Mapping[str, Any]]) -> list[OCRWord]:
    """Map Textract WORD blocks to :class:`OCRWord`, in reading order as returned."""
    words: list[OCRWord] = []
    for block in blocks:
        if block.get("BlockType") != "WORD":
            continue
        text = str(block.get("Text", "")).strip()
        if not text:
            continue
        box = block["Geometry"]["BoundingBox"]
        left, top = float(box["Left"]), float(box["Top"])
        right, bottom = left + float(box["Width"]), top + float(box["Height"])
        words.append(
            OCRWord(
                text=text,
                confidence=round(
                    min(max(float(block.get("Confidence", 0.0)), 0.0), 100.0) / 100.0, 4
                ),
                bbox=(_clamp(left), _clamp(top), _clamp(right), _clamp(bottom)),
            )
        )
    return words


def _clamp(value: float) -> float:
    return round(min(max(value, 0.0), 1.0), 6)


class TextractOCR:
    """:class:`faxfhir_core.providers.OCRProvider` backed by AWS Textract."""

    name = ENGINE
    version = API_VERSION

    def __init__(self, *, client: Any | None = None, region_name: str | None = None) -> None:
        if client is None:
            import boto3

            client = boto3.client("textract", region_name=region_name)
        self._client = client

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        response = self._client.detect_document_text(Document={"Bytes": png})
        return OCRPage(
            page=page,
            words=words_from_blocks(response.get("Blocks", [])),
            engine=ENGINE,
            engine_version=API_VERSION,
        )
