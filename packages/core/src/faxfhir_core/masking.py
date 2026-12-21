"""Hide Social Security numbers in OCR output before anything stores or sends it.

A referral does not need an SSN, so the pipeline must not keep one (docs/SECURITY.md).
Two forms are masked:

* ``123-45-6789`` (also with dots or partly crossed out), wherever it stands;
* nine digits in any grouping, or the last four, right after a label such as ``SSN`` or
  ``Social Security No``. Without the label nine digits stay: some insurers use them as
  member IDs, and hiding one of those would lose a critical field.

An SSN the OCR misreads can slip through. The original fax is kept as received.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from faxfhir_core.providers import OCRWord

MASK = "***"

_DASHED = re.compile(r"(?<![0-9A-Za-z])[\dxX*]{3}[-\u2013.][\dxX*]{2}[-\u2013.]\d{4}(?!\d)")
_LABEL = re.compile(r"^(ssn|ss#|ssno|socsec)", re.IGNORECASE)
_FILLER = re.compile(r"^(number|num|no|nr|#|is)?[\W_]*$", re.IGNORECASE)
_DIGITS = re.compile(r"^[\dxX*OoIl|]+$")
"""Digits as OCR reads them next to a label, with the usual look-alikes."""
_EDGES = " .,:;#()[]-\u2013"
_MAX_FILLERS = 3
_FULL, _LAST_FOUR = 9, 4


def _label_length(words: Sequence[OCRWord], at: int) -> int:
    """How many words from ``at`` on form an SSN label (0 for none)."""
    text = re.sub(r"[.\s]", "", words[at].text)
    if _LABEL.match(text):
        return 1
    following = words[at + 1].text if at + 1 < len(words) else ""
    if text.lower().endswith("social") and following.lower().startswith("security"):
        return 2
    return 0


def _labelled_value(words: Sequence[OCRWord], start: int) -> range:
    """Indexes of the words that hold the number after a label ending before ``start``."""
    at = start
    while at < min(len(words), start + _MAX_FILLERS) and _FILLER.match(words[at].text.strip()):
        at += 1
    digits, end = 0, at
    while end < len(words) and digits < _FULL:
        compact = re.sub(r"[-\u2013.]", "", words[end].text.strip(_EDGES))
        if not compact:
            end += 1
            continue
        if not _DIGITS.match(compact) or digits + len(compact) > _FULL:
            break
        digits += len(compact)
        end += 1
    return range(at, end) if digits in (_LAST_FOUR, _FULL) else range(0)


def mask_ssn(words: Sequence[OCRWord]) -> list[OCRWord]:
    """The same words with every recognised SSN replaced by :data:`MASK`."""
    out = [replace(w, text=_DASHED.sub(MASK, w.text)) for w in words]
    for index in range(len(words)):
        length = _label_length(words, index)
        if not length:
            continue
        for hidden in _labelled_value(words, index + length):
            out[hidden] = replace(out[hidden], text=MASK)
        # "SSN:123456789" in one word: the number is glued to its label.
        last = index + length - 1
        out[last] = replace(out[last], text=re.sub(r"\d{9}(?!\d)", MASK, out[last].text))
    return out


def is_masked(word: OCRWord) -> bool:
    return MASK in word.text
