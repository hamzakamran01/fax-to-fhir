"""Geometry helpers over OCR words, shared by the rule-based parsers.

:func:`lines_from_ocr` groups words into visual lines (vertical overlap, left to
right), so a parser can work with text as it appears on the page instead of the
engine's reading order, which interleaves the boxes of a form.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from faxfhir_core.providers import OCRPage, OCRWord

__all__ = ["TextLine", "lines_from_ocr"]


@dataclass(frozen=True, slots=True)
class TextLine:
    """Words on one visual line, left to right, with each word's character span."""

    page: int
    words: tuple[OCRWord, ...]
    text: str
    spans: tuple[tuple[int, int], ...]


def lines_from_ocr(pages: Sequence[OCRPage]) -> list[TextLine]:
    """Group OCR words into lines by vertical overlap, in reading order."""
    lines: list[TextLine] = []
    for page in pages:
        rows: list[list[OCRWord]] = []
        for word in sorted(page.words, key=lambda w: ((w.bbox[1] + w.bbox[3]) / 2, w.bbox[0])):
            if not word.text.strip():
                continue
            center = (word.bbox[1] + word.bbox[3]) / 2
            height = max(word.bbox[3] - word.bbox[1], 1e-6)
            if rows:
                last = rows[-1]
                last_center = sum((w.bbox[1] + w.bbox[3]) / 2 for w in last) / len(last)
                last_height = max(w.bbox[3] - w.bbox[1] for w in last)
                if abs(center - last_center) <= 0.5 * max(height, last_height):
                    last.append(word)
                    continue
            rows.append([word])
        for row in rows:
            ordered = tuple(sorted(row, key=lambda w: w.bbox[0]))
            spans: list[tuple[int, int]] = []
            cursor = 0
            for word in ordered:
                spans.append((cursor, cursor + len(word.text)))
                cursor += len(word.text) + 1
            text = " ".join(w.text for w in ordered)
            lines.append(TextLine(page.page, ordered, text, tuple(spans)))
    return lines
