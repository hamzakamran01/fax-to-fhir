"""Label-anchored reading of a form page from OCR words.

A referral form prints a label and its value either on the same line
("DOB: 03/27/1987") or in a box, the label above the value. :func:`find_labels`
locates every known label on a page; :func:`value_after` reads the value that
belongs to one label occurrence:

1. **Right**: words on the label's line, after it, up to the next label or a
   wide gap.
2. **Below**: when nothing is to the right, the first line under the label,
   inside the label's column. The column ends where the next label on the
   label's own line starts, which is how boxed forms and table headers work.

Everything is pure geometry over normalized coordinates (0 to 1, origin top-left).
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from faxfhir_core.ocr_layout import TextLine
from faxfhir_core.providers import OCRWord

_NON_ALNUM = re.compile(r"[^0-9a-z#]+")

FIRST_GAP = 0.32
"""Widest gap allowed between a label and the first word of its value (key-value tables)."""
WORD_GAP = 0.045
"""Widest gap between two words of one value; wider means the next column."""
BELOW_LINES = 3.2
"""How far below a label (in label heights) its value may start."""
COLUMN_SLACK = 0.02
DEFAULT_COLUMN = 0.42


def norm(text: str) -> str:
    """Lowercase, punctuation removed except ``#`` (as in "Group #")."""
    return _NON_ALNUM.sub("", text.casefold())


@dataclass(frozen=True, slots=True)
class LabelSpec:
    """One way a field is labeled. ``tokens`` are normalized words."""

    key: str
    tokens: tuple[str, ...]
    strict: bool
    """A one-word label that is also a common word: it must look like a label
    (ends with a colon, or is printed in capitals)."""


def spec(key: str, phrase: str) -> LabelSpec:
    tokens = tuple(t for t in (norm(p) for p in phrase.split()) if t)
    return LabelSpec(key=key, tokens=tokens, strict=len(tokens) == 1 and len(tokens[0]) > 3)


@dataclass(frozen=True, slots=True)
class LabelHit:
    key: str
    page: int
    line_index: int
    start: int
    """Index of the first label word in the line."""
    end: int
    """Index after the last label word."""
    box: tuple[float, float, float, float]
    inline: bool = False
    """Printed with a colon ("DOB:"): the value is on the same line, never below."""

    @property
    def center(self) -> tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)

    @property
    def height(self) -> float:
        return max(self.box[3] - self.box[1], 0.004)


@dataclass(frozen=True, slots=True)
class ValueRead:
    """Words read for one label, in page order, and where they came from."""

    page: int
    words: tuple[OCRWord, ...]
    how: str  # right | below

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words).strip()

    @property
    def ocr_confidence(self) -> float:
        if not self.words:
            return 0.0
        return sum(w.confidence for w in self.words) / len(self.words)

    @property
    def box(self) -> tuple[float, float, float, float]:
        return (
            min(w.bbox[0] for w in self.words),
            min(w.bbox[1] for w in self.words),
            max(w.bbox[2] for w in self.words),
            max(w.bbox[3] for w in self.words),
        )


_TRIPLE = re.compile(r"(.)\1\1")


def is_rule_artifact(text: str) -> bool:
    """OCR of a printed rule or dotted line: "eee", "nnn", "-----", "ieee"."""
    t = norm(text)
    if not t:
        return not any(c.isalnum() for c in text) and len(text) > 2
    if t.isdigit() or not _TRIPLE.search(t):
        return False
    return max(t.count(c) for c in set(t)) / len(t) >= 0.6


def _looks_like_label(word: OCRWord) -> bool:
    text = word.text.strip()
    letters = [c for c in text if c.isalpha()]
    return text.endswith(":") or (len(letters) >= 2 and all(c.isupper() for c in letters))


def _union(words: Sequence[OCRWord]) -> tuple[float, float, float, float]:
    return (
        min(w.bbox[0] for w in words),
        min(w.bbox[1] for w in words),
        max(w.bbox[2] for w in words),
        max(w.bbox[3] for w in words),
    )


def _one_edit(a: str, b: str) -> bool:
    """True when ``a`` and ``b`` differ by one substituted character."""
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b, strict=True)) == 1


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance; labels are short, so the plain table is enough."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def _token_match(
    label: LabelSpec, words: Sequence[OCRWord], normed: Sequence[str], *, fuzzy: bool = False
) -> bool:
    if not fuzzy:
        return tuple(normed) == label.tokens
    # OCR-tolerant short labels ("Dos:" for "DOB:"): one substitution, colon required.
    if len(label.tokens) == 1:
        return (
            3 <= len(label.tokens[0]) <= 5
            and words[-1].text.rstrip().endswith(":")
            and _one_edit(normed[0], label.tokens[0])
        )
    # Printed form headers in capitals ("CIRST NAME", "MATE OF BIRTH"): one edit in
    # the whole phrase. Without this the garbled header is read as the value.
    return (
        all(_looks_like_label(w) for w in words)
        and sum(len(t) for t in label.tokens) >= 7
        and sum(_edit_distance(a, b) for a, b in zip(normed, label.tokens, strict=True)) <= 1
    )


def find_labels(lines: Sequence[TextLine], specs: Sequence[LabelSpec]) -> list[LabelHit]:
    """Every label occurrence, longest labels first so "Member ID" wins over "ID".

    Punctuation-only words ("/" in "City / State / ZIP") are skipped when
    matching, so a label matches however the separators were printed.
    """
    ordered = sorted(specs, key=lambda s: len(s.tokens), reverse=True)
    hits: list[LabelHit] = []
    for index, line in enumerate(lines):
        kept = [(i, norm(w.text)) for i, w in enumerate(line.words)]
        kept = [(i, t) for i, t in kept if t]
        used: set[int] = set()
        # Longer labels first; at each length, exact matches claim their words
        # before OCR-tolerant ones are tried.
        passes = sorted(
            ((len(label.tokens), fuzzy, label) for label in ordered for fuzzy in (False, True)),
            key=lambda p: (-p[0], p[1]),
        )
        for _, fuzzy, label in passes:
            n = len(label.tokens)
            for start in range(len(kept) - n + 1):
                window = kept[start : start + n]
                positions = [i for i, _ in window]
                if used.intersection(positions):
                    continue
                words = [line.words[i] for i in positions]
                if not _token_match(label, words, [t for _, t in window], fuzzy=fuzzy):
                    continue
                # One label is one phrase: its words sit close together. Separate
                # boxes headed "CITY", "STATE", "ZIP" are three labels, not one.
                if any(b.bbox[0] - a.bbox[2] > WORD_GAP for a, b in itertools.pairwise(words)):
                    continue
                last = words[-1]
                first_on_line = positions[0] == 0 and len(line.words) > n
                if label.strict and not (_looks_like_label(last) or first_on_line):
                    continue
                used.update(range(positions[0], positions[-1] + 1))
                hits.append(
                    LabelHit(
                        label.key,
                        line.page,
                        index,
                        positions[0],
                        positions[-1] + 1,
                        _union(words),
                        inline=last.text.rstrip().endswith(":"),
                    )
                )
    return hits


def _label_positions(hits: Sequence[LabelHit]) -> dict[tuple[int, int], set[int]]:
    """(page, line index) to the word indexes that belong to a label."""
    positions: dict[tuple[int, int], set[int]] = {}
    for hit in hits:
        positions.setdefault((hit.page, hit.line_index), set()).update(range(hit.start, hit.end))
    return positions


class PageReader:
    """Reads label values on one set of lines (one page)."""

    def __init__(self, lines: Sequence[TextLine], hits: Sequence[LabelHit]) -> None:
        self.lines = lines
        self.hits = list(hits)
        self._label_words = _label_positions(hits)
        self._hits_by_line: dict[int, list[LabelHit]] = {}
        for hit in hits:
            self._hits_by_line.setdefault(hit.line_index, []).append(hit)

    def _is_label_word(self, line_index: int, word_index: int) -> bool:
        page = self.lines[line_index].page
        return word_index in self._label_words.get((page, line_index), set())

    def right_of(self, hit: LabelHit) -> list[OCRWord]:
        line = self.lines[hit.line_index]
        words: list[OCRWord] = []
        last_x = hit.box[2]
        for index in range(hit.end, len(line.words)):
            word = line.words[index]
            if self._is_label_word(hit.line_index, index):
                break
            gap = word.bbox[0] - last_x
            if gap > (FIRST_GAP if not words else WORD_GAP):
                break
            words.append(word)
            last_x = word.bbox[2]
        return words

    def column_end(self, hit: LabelHit) -> float:
        """Where the label's column ends: the next label to its right on its line."""
        later = [
            h.box[0]
            for h in self._hits_by_line.get(hit.line_index, [])
            if h.box[0] > hit.box[2] - 1e-6
        ]
        return min(later) - 0.005 if later else min(1.0, hit.box[0] + DEFAULT_COLUMN)

    def below(self, hit: LabelHit, *, max_lines: int = 1) -> list[OCRWord]:
        top = hit.box[3]
        limit = top + BELOW_LINES * hit.height
        left = hit.box[0] - COLUMN_SLACK
        right = self.column_end(hit)
        collected: list[OCRWord] = []
        taken = 0
        for index in range(hit.line_index + 1, len(self.lines)):
            line = self.lines[index]
            if line.page != hit.page:
                break
            line_top = min(w.bbox[1] for w in line.words)
            if line_top > limit:
                break
            row: list[OCRWord] = []
            for word_index, word in enumerate(line.words):
                if word.bbox[0] < left or word.bbox[0] >= right:
                    continue
                if self._is_label_word(index, word_index):
                    row = []
                    break
                if row and word.bbox[0] - row[-1].bbox[2] > WORD_GAP:
                    break
                row.append(word)
            if not row:
                if collected:
                    break
                continue
            collected.extend(row)
            taken += 1
            if taken >= max_lines:
                break
            limit = max(w.bbox[3] for w in row) + 1.6 * hit.height
        return collected

    def value(self, hit: LabelHit, *, max_lines: int = 1) -> ValueRead | None:
        words = [w for w in self.right_of(hit) if not is_rule_artifact(w.text)]
        how = "right"
        if not words and not hit.inline:
            words = self.below(hit, max_lines=max_lines)
            how = "below"
        words = [w for w in words if not is_rule_artifact(w.text)]
        if not words:
            return None
        return ValueRead(hit.page, tuple(words), how)

    def line_below(self, read: ValueRead) -> list[OCRWord]:
        """Words on the line just under a value, starting near its left edge."""
        x0, _, _, y1 = read.box
        height = max(w.bbox[3] - w.bbox[1] for w in read.words)
        for line in self.lines:
            if line.page != read.page:
                continue
            top = min(w.bbox[1] for w in line.words)
            if y1 < top <= y1 + 2.2 * height:
                row = [
                    w for w in line.words if x0 - COLUMN_SLACK <= w.bbox[0] < x0 + DEFAULT_COLUMN
                ]
                if row:
                    return row
        return []


HORIZONTAL_WEIGHT = 0.25
"""Sections are horizontal bands: across the page counts a quarter of down the page."""


def distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Section distance between two points: vertical offset dominates."""
    return float(((HORIZONTAL_WEIGHT * (a[0] - b[0])) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)


def nearest(
    hits: Sequence[LabelHit], anchors: Mapping[str, LabelHit | None], side: str
) -> list[LabelHit]:
    """Hits closer to ``anchors[side]`` than to any other anchor, nearest first.

    Separates fields printed in both the patient and the provider section
    (name, phone, fax, address). Without anchors the hits keep page order.
    """
    own = anchors.get(side)
    if own is None:
        return list(hits)
    others = [a for k, a in anchors.items() if k != side and a is not None]
    chosen = [
        h
        for h in hits
        if h.page == own.page
        and all(
            distance(h.center, own.center) <= distance(h.center, o.center)
            for o in others
            if o.page == h.page
        )
    ]
    return sorted(chosen, key=lambda h: distance(h.center, own.center))
