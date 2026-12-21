"""OCR agreement: does the extracted value match the OCR text inside its evidence box?

The model reads the page image and the OCR text; the OCR engine reads only the
image. When the model's value and the OCR words under the cited box disagree,
either the model hallucinated or the OCR misread, and a human should look. The
score is a normalized edit similarity in [0, 1].

Similarity is the wrong test for identifiers: a 12-digit member ID with one wrong
digit is 92 percent similar and entirely wrong. Those fields use :func:`exact_agreement`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from faxfhir_core.providers import OCRWord
from faxfhir_core.schemas.extraction import BoundingBox

AGREE_THRESHOLD = 0.85
"""At or above: agrees. Starting value, tuned on the dev split (task 2.6)."""

_NORMALIZE = re.compile(r"[^0-9a-z]+")


def normalize(text: str) -> str:
    """Lowercase alphanumerics only: punctuation and spacing differ between readers."""
    return _NORMALIZE.sub("", text.lower())


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b))
            )
        previous = current
    return previous[-1]


def similarity(a: str, b: str) -> float:
    left, right = normalize(a), normalize(b)
    if not left and not right:
        return 1.0
    longest = max(len(left), len(right))
    return 1.0 - levenshtein(left, right) / longest


def _overlap(word: tuple[float, float, float, float], box: BoundingBox) -> float:
    """Fraction of the word's area inside the box."""
    x0, y0, x1, y1 = word
    width = max(0.0, min(x1, box.x1) - max(x0, box.x0))
    height = max(0.0, min(y1, box.y1) - max(y0, box.y0))
    area = max((x1 - x0) * (y1 - y0), 1e-12)
    return width * height / area


def _inside(words: Sequence[OCRWord], box: BoundingBox, min_overlap: float = 0.5) -> list[OCRWord]:
    """The words mostly inside ``box``, in reading order (top then left)."""
    inside = [w for w in words if _overlap(w.bbox, box) >= min_overlap]
    return sorted(inside, key=lambda w: (round(w.bbox[1], 2), w.bbox[0]))


def words_in_box(words: Sequence[OCRWord], box: BoundingBox, *, min_overlap: float = 0.5) -> str:
    """OCR text of the words mostly inside ``box``."""
    return " ".join(w.text for w in _inside(words, box, min_overlap))


@dataclass(frozen=True, slots=True)
class Agreement:
    score: float
    agrees: bool
    ocr_found: bool
    """False when no OCR word falls inside the cited box (evidence points at nothing)."""
    ocr_confidence: float = 1.0
    """How sure the OCR was of the words that agree: the least sure one counts. The model
    sees the OCR text and may copy it, so agreement with a guess confirms nothing."""


_SEPARATORS = re.compile(r"[\s:#|]+")


def exact_agreement(value: str, words: Sequence[OCRWord], box: BoundingBox) -> Agreement:
    """For identifiers, numbers, dates and codes: both readers saw the same characters.

    ``value`` must equal a run of whole OCR tokens in the box. A label in the box is
    fine ("ID: W123"); a value cut out of a longer number is not.
    """
    inside = _inside(words, box)
    ocr_text = " ".join(w.text for w in inside)
    if not normalize(ocr_text):
        return Agreement(score=0.0, agrees=False, ocr_found=False)
    target = normalize(value)
    tokens = [
        (token, word.confidence)
        for word in inside
        for part in _SEPARATORS.split(word.text)
        if (token := normalize(part))
    ]
    for start in range(len(tokens)):
        joined, sure = "", 1.0
        for token, confidence in tokens[start:]:
            joined += token
            sure = min(sure, confidence)
            if joined == target:
                return Agreement(1.0, agrees=True, ocr_found=True, ocr_confidence=round(sure, 4))
            if len(joined) > len(target):
                break
    return Agreement(score=round(similarity(value, ocr_text), 4), agrees=False, ocr_found=True)


def ocr_agreement(value: str, words: Sequence[OCRWord], box: BoundingBox) -> Agreement:
    ocr_text = words_in_box(words, box)
    if not normalize(ocr_text):
        return Agreement(score=0.0, agrees=False, ocr_found=False)
    score = similarity(value, ocr_text)
    # The box may hold a label too ("DOB: 04/02/1961"): accept a value contained in it.
    if normalize(value) and normalize(value) in normalize(ocr_text):
        score = max(score, AGREE_THRESHOLD)
    return Agreement(score=round(score, 4), agrees=score >= AGREE_THRESHOLD, ocr_found=True)


_SAME_WORD = 0.6
"""Similar enough to be one reading of the word, and not the label printed next to it."""


def least_sure_word(value: str, words: Sequence[OCRWord], box: BoundingBox) -> float:
    """Lowest OCR confidence among the words in ``box`` that read a part of ``value``.

    1.0 when none does: then there is nothing to doubt here, and the agreement score decides.
    """
    parts = [part for part in value.split() if normalize(part)]
    return min(
        (
            word.confidence
            for word in _inside(words, box)
            if normalize(word.text) and any(similarity(word.text, p) >= _SAME_WORD for p in parts)
        ),
        default=1.0,
    )
