"""Prior authorization packet module (PRD F18).

Three pure, deterministic pieces, no model calls:

* :func:`parse_determination` reads a payer determination fax (pages the
  classifier labeled ``prior_auth_decision``) from OCR words: outcome,
  reference number, member, requesting provider, service and notice date.
  Every value carries evidence (page, box, raw text), like an extraction.
* :func:`suggest_links` ranks referrals the determination may belong to.
  It only suggests; a person confirms the link.
* :func:`build_checklist` drafts the prior auth checklist for a referral:
  which items a payer usually asks for are present, which are missing, and
  what a linked determination asks for next.

Why rules and not a model: determination notices are short, labeled forms. A
parser with evidence is auditable, costs nothing and cannot be steered by text
on the fax. Anything it cannot read stays empty for a person to fill.

The determination holds PHI (member name and id). It is stored, never logged.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from faxfhir_core.matching import jaro_winkler
from faxfhir_core.providers import OCRPage, OCRWord
from faxfhir_core.reference.payers import normalize_text
from faxfhir_core.review import ICD10_PATH, FinalValue
from faxfhir_core.schemas import DocType, Evidence, Extracted
from faxfhir_core.schemas.extraction import BoundingBox
from faxfhir_core.validators.npi import is_valid_npi

PARSER_VERSION = "1"
"""Bump on any change to the determination parser; stored with every result."""
RULES_VERSION = "1"
"""Bump on any change to the checklist rules."""

LABELED_CONFIDENCE = 0.9
"""Pattern certainty when a value follows its label on the same line."""
FALLBACK_CONFIDENCE = 0.6
"""Pattern certainty when the outcome comes from body text, not a "Decision" line."""


# --------------------------------------------------------------------------- determination


class DeterminationOutcome(StrEnum):
    APPROVED = "approved"
    PARTIALLY_APPROVED = "partially_approved"
    DENIED = "denied"
    PENDED = "pended"


class Determination(BaseModel):
    """What a payer determination fax says, with evidence for every value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Extracted[DeterminationOutcome] = Extracted[DeterminationOutcome]()
    reference_number: Extracted[str] = Extracted[str]()
    member_name: Extracted[str] = Extracted[str]()
    member_id: Extracted[str] = Extracted[str]()
    requesting_npi: Extracted[str] = Extracted[str]()
    service: Extracted[str] = Extracted[str]()
    notice_date: Extracted[dt.date] = Extracted[dt.date]()
    parser_version: str = PARSER_VERSION

    @property
    def found(self) -> int:
        """How many fields were read (for logs and counts)."""
        return sum(
            1
            for name in type(self).model_fields
            if name != "parser_version" and getattr(self, name).value is not None
        )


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


def _evidence(line: TextLine, start: int, end: int) -> tuple[Evidence, float]:
    """Evidence for ``line.text[start:end]`` and the mean OCR confidence of its words."""
    words = [w for w, (a, b) in zip(line.words, line.spans, strict=True) if a < end and b > start]
    if not words:  # pragma: no cover  (a regex match always covers a word)
        words = list(line.words)
    box = BoundingBox(
        x0=min(w.bbox[0] for w in words),
        y0=min(w.bbox[1] for w in words),
        x1=max(w.bbox[2] for w in words),
        y1=max(w.bbox[3] for w in words),
    )
    ocr_confidence = sum(w.confidence for w in words) / len(words)
    return Evidence(page=line.page, bbox=box, raw_text=line.text[start:end]), ocr_confidence


def _labeled[T](
    lines: Sequence[TextLine],
    pattern: re.Pattern[str],
    convert: type[T] | None = None,
    *,
    parse: object = None,
) -> Extracted[T]:
    """The first value that ``pattern`` (group ``v``) finds after its label."""
    for line in lines:
        match = pattern.search(line.text)
        if match is None:
            continue
        raw = match.group("v").strip(" :#.,;")
        if not raw:
            continue
        value: object = raw
        if callable(parse):
            value = parse(raw)
            if value is None:
                continue
        start = match.start("v") + (len(match.group("v")) - len(match.group("v").lstrip(" :#")))
        evidence, ocr_confidence = _evidence(line, start, start + len(raw))
        return Extracted[T](
            value=value,
            confidence=round(LABELED_CONFIDENCE * ocr_confidence, 3),
            evidence=evidence,
        )
    return Extracted[T]()


_STOP = r"(?=\s+(?:member\s*id|member\s*#|reference|ref\.?|npi|auth\w*\s*(?:#|no|number))\b|$)"
_MEMBER_ID = re.compile(
    r"\bmember\s*(?:id|#|number|no\.?)\s*[:#]?\s*(?P<v>[A-Z0-9][A-Z0-9-]{3,24})", re.I
)
_MEMBER_NAME = re.compile(rf"\b(?:member|patient)(?:\s*name)?\s*:\s*(?P<v>.+?){_STOP}", re.I)
_REFERENCE = re.compile(
    r"\b(?:reference|ref\.?|authorization|auth|case|tracking)\s*(?:#|no\.?|number|id)\s*[:#]?\s*"
    r"(?P<v>[A-Z0-9][A-Z0-9-]{3,24})",
    re.I,
)
_NPI = re.compile(r"\bNPI\s*[:#]?\s*(?P<v>\d{10})\b", re.I)
_SERVICE = re.compile(rf"\b(?:service|procedure|requested service)\s*:\s*(?P<v>.+?){_STOP}", re.I)
_DATE = re.compile(
    r"\b(?:date of (?:notice|determination|decision)|notice date|determination date|date)\s*:\s*"
    r"(?P<v>\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\.? \d{1,2},? \d{4})",
    re.I,
)
_DECISION_LINE = re.compile(r"\b(?:decision|determination|status|outcome)\s*:\s*(?P<v>.+)$", re.I)

# Denials first: "not authorized" contains "authorized".
_OUTCOME_WORDS: tuple[tuple[re.Pattern[str], DeterminationOutcome], ...] = (
    (
        re.compile(r"\bpartial(?:ly)?\s+(?:approved|authori[sz]ed)\b", re.I),
        DeterminationOutcome.PARTIALLY_APPROVED,
    ),
    (
        re.compile(
            r"\b(?:denied|denial|not\s+(?:approved|authori[sz]ed)|does not meet|adverse)\b", re.I
        ),
        DeterminationOutcome.DENIED,
    ),
    (
        re.compile(
            r"\b(?:pended|pending|additional (?:clinical )?information"
            r" (?:is )?(?:required|requested))\b",
            re.I,
        ),
        DeterminationOutcome.PENDED,
    ),
    (re.compile(r"\b(?:approved|authori[sz]ed|certified)\b", re.I), DeterminationOutcome.APPROVED),
)

_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
        start=1,
    )
}


def parse_notice_date(raw: str) -> dt.date | None:
    """US (``MM/DD/YYYY``), ISO, or ``Month D, YYYY``; None when it is not a real date."""
    raw = raw.strip()
    try:
        if "/" in raw:
            month, day, year = (int(p) for p in raw.split("/"))
            if year < 100:
                year += 2000
            return dt.date(year, month, day)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            return dt.date.fromisoformat(raw)
        match = re.fullmatch(r"([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})", raw)
        if match:
            month_no = _MONTHS.get(match.group(1)[:3].lower())
            if month_no is None:
                return None
            return dt.date(int(match.group(3)), month_no, int(match.group(2)))
    except ValueError:
        return None
    return None


def _outcome(lines: Sequence[TextLine]) -> Extracted[DeterminationOutcome]:
    def first(
        candidates: Sequence[tuple[TextLine, int, int]], certainty: float
    ) -> Extracted[DeterminationOutcome]:
        for line, offset, _ in candidates:
            segment = line.text[offset:]
            for pattern, outcome in _OUTCOME_WORDS:
                match = pattern.search(segment)
                if match:
                    start = offset + match.start()
                    evidence, ocr_confidence = _evidence(line, start, offset + match.end())
                    return Extracted[DeterminationOutcome](
                        value=outcome,
                        confidence=round(certainty * ocr_confidence, 3),
                        evidence=evidence,
                    )
        return Extracted[DeterminationOutcome]()

    labeled = []
    for line in lines:
        match = _DECISION_LINE.search(line.text)
        if match:
            labeled.append((line, match.start("v"), match.end("v")))
    found = first(labeled, LABELED_CONFIDENCE)
    if found.value is not None:
        return found
    return first([(line, 0, len(line.text)) for line in lines], FALLBACK_CONFIDENCE)


def parse_determination(pages: Sequence[OCRPage]) -> Determination:
    """Read a payer determination from OCR words. Missing fields stay empty."""
    lines = lines_from_ocr(pages)
    npi = _labeled(lines, _NPI, str)
    if npi.value is not None and not is_valid_npi(npi.value):
        npi = Extracted[str](
            value=npi.value, confidence=round(npi.confidence / 2, 3), evidence=npi.evidence
        )
    return Determination(
        outcome=_outcome(lines),
        reference_number=_labeled(lines, _REFERENCE, str),
        member_name=_labeled(lines, _MEMBER_NAME, str),
        member_id=_labeled(lines, _MEMBER_ID, str),
        requesting_npi=npi,
        service=_labeled(lines, _SERVICE, str),
        notice_date=_labeled(lines, _DATE, dt.date, parse=parse_notice_date),
    )


# --------------------------------------------------------------------------- linking


@dataclass(frozen=True, slots=True)
class ReferralCandidate:
    """A referral segment a determination might belong to (from its final values)."""

    document_id: uuid.UUID
    segment_no: int
    given_name: str | None
    family_name: str | None
    member_id: str | None
    referrer_npi: str | None
    received_at: dt.datetime


class LinkReason(StrEnum):
    MEMBER_ID = "member_id"
    NAME = "name"
    REQUESTING_PROVIDER = "requesting_provider"


@dataclass(frozen=True, slots=True)
class LinkSuggestion:
    candidate: ReferralCandidate
    score: float
    reasons: tuple[LinkReason, ...]
    strong: bool
    """Member id plus a second signal: the suggestion staff will usually confirm."""


NAME_MATCH_THRESHOLD = 0.9


def normalize_member_id(value: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _name_score(printed: str, given: str | None, family: str | None) -> float:
    """Best Jaro-Winkler of the printed name against both name orders."""
    if not printed or not (given or family):
        return 0.0
    text = normalize_text(printed.replace(",", " "))
    g, f = normalize_text(given or ""), normalize_text(family or "")
    options = [f"{g} {f}".strip(), f"{f} {g}".strip()]
    return max(jaro_winkler(text, option) for option in options)


def suggest_links(
    determination: Determination, candidates: Sequence[ReferralCandidate]
) -> list[LinkSuggestion]:
    """Referrals ranked by evidence that the determination is about them (best first)."""
    member = normalize_member_id(determination.member_id.value)
    npi = determination.requesting_npi.value
    printed = determination.member_name.value or ""
    suggestions: list[LinkSuggestion] = []
    for c in candidates:
        reasons: list[LinkReason] = []
        score = 0.0
        if member and member == normalize_member_id(c.member_id):
            reasons.append(LinkReason.MEMBER_ID)
            score += 0.6
        if _name_score(printed, c.given_name, c.family_name) >= NAME_MATCH_THRESHOLD:
            reasons.append(LinkReason.NAME)
            score += 0.3
        if npi and c.referrer_npi and npi == c.referrer_npi:
            reasons.append(LinkReason.REQUESTING_PROVIDER)
            score += 0.1
        if not reasons:
            continue
        strong = LinkReason.MEMBER_ID in reasons and len(reasons) > 1
        suggestions.append(LinkSuggestion(c, round(score, 2), tuple(reasons), strong))
    suggestions.sort(key=lambda s: (-s.score, -s.candidate.received_at.timestamp()))
    return suggestions


# --------------------------------------------------------------------------- checklist


class ChecklistItem(StrEnum):
    COVERAGE = "coverage"
    DIAGNOSIS = "diagnosis"
    REQUESTED_SERVICE = "requested_service"
    ORDERING_PROVIDER = "ordering_provider"
    CLINICAL_NOTES = "clinical_notes"
    SUPPORTING_RESULTS = "supporting_results"
    INSURANCE_CARD = "insurance_card"
    AUTHORIZATION_NUMBER = "authorization_number"
    ADDITIONAL_INFORMATION = "additional_information"
    PEER_TO_PEER = "peer_to_peer"


class ItemLevel(StrEnum):
    REQUIRED = "required"
    RECOMMENDED = "recommended"


class ItemStatus(StrEnum):
    MET = "met"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class ItemRule:
    item: ChecklistItem
    level: ItemLevel
    label: str
    hint: str


ITEM_RULES: Mapping[ChecklistItem, ItemRule] = {
    r.item: r
    for r in (
        ItemRule(
            ChecklistItem.COVERAGE,
            ItemLevel.REQUIRED,
            "Payer and member ID",
            "Every prior auth request names the plan and the member",
        ),
        ItemRule(
            ChecklistItem.DIAGNOSIS,
            ItemLevel.REQUIRED,
            "Diagnosis (ICD-10-CM)",
            "Medical necessity is judged against coded diagnoses",
        ),
        ItemRule(
            ChecklistItem.REQUESTED_SERVICE,
            ItemLevel.REQUIRED,
            "Requested service",
            "The request must say what is to be authorized",
        ),
        ItemRule(
            ChecklistItem.ORDERING_PROVIDER,
            ItemLevel.REQUIRED,
            "Ordering provider NPI",
            "Payers identify the requesting provider by a valid NPI",
        ),
        ItemRule(
            ChecklistItem.CLINICAL_NOTES,
            ItemLevel.REQUIRED,
            "Clinical notes",
            "Recent notes that support medical necessity",
        ),
        ItemRule(
            ChecklistItem.SUPPORTING_RESULTS,
            ItemLevel.RECOMMENDED,
            "Supporting results",
            "Labs or imaging that back the request, when relevant",
        ),
        ItemRule(
            ChecklistItem.INSURANCE_CARD,
            ItemLevel.RECOMMENDED,
            "Insurance card copy",
            "Front and back, to confirm plan and group",
        ),
        ItemRule(
            ChecklistItem.AUTHORIZATION_NUMBER,
            ItemLevel.REQUIRED,
            "Authorization number",
            "Record the payer's reference so the visit and the claim can cite it",
        ),
        ItemRule(
            ChecklistItem.ADDITIONAL_INFORMATION,
            ItemLevel.REQUIRED,
            "Additional clinical information",
            "The payer asked for more information or denied for medical necessity",
        ),
        ItemRule(
            ChecklistItem.PEER_TO_PEER,
            ItemLevel.RECOMMENDED,
            "Peer-to-peer review",
            "After a denial the ordering provider can ask to discuss it with the payer",
        ),
    )
}


@dataclass(frozen=True, slots=True)
class ChecklistEntry:
    item: ChecklistItem
    level: ItemLevel
    status: ItemStatus
    label: str
    hint: str


def _present(values: Mapping[str, FinalValue], invalid: Collection[str], path: str) -> bool:
    return bool(values.get(path)) and path not in invalid


def build_checklist(
    values: Mapping[str, FinalValue],
    *,
    attachments: Collection[DocType],
    invalid_paths: Collection[str] = (),
    determination: Determination | None = None,
) -> list[ChecklistEntry]:
    """The prior auth checklist for one referral segment, in a fixed order.

    ``attachments`` are the document types among the segment's pages;
    ``invalid_paths`` are fields whose value failed validation (they count as
    missing). A linked ``determination`` adds what the payer's answer requires.
    """

    def has(*paths: str) -> bool:
        return all(_present(values, invalid_paths, p) for p in paths)

    met: dict[ChecklistItem, bool] = {
        ChecklistItem.COVERAGE: has("coverage.payer_name", "coverage.member_id"),
        ChecklistItem.DIAGNOSIS: has(ICD10_PATH),
        ChecklistItem.REQUESTED_SERVICE: has("referral.service") or has("referral.specialty"),
        ChecklistItem.ORDERING_PROVIDER: has("referrer.npi"),
        ChecklistItem.CLINICAL_NOTES: DocType.CLINICAL_NOTES in attachments,
        ChecklistItem.SUPPORTING_RESULTS: DocType.LAB_RESULT in attachments,
        ChecklistItem.INSURANCE_CARD: DocType.INSURANCE_CARD in attachments,
    }
    outcome = determination.outcome.value if determination else None
    if outcome in (DeterminationOutcome.APPROVED, DeterminationOutcome.PARTIALLY_APPROVED):
        assert determination is not None  # noqa: S101  (outcome implies a determination)
        met[ChecklistItem.AUTHORIZATION_NUMBER] = determination.reference_number.value is not None
    if outcome in (DeterminationOutcome.DENIED, DeterminationOutcome.PENDED):
        met[ChecklistItem.ADDITIONAL_INFORMATION] = False
    if outcome is DeterminationOutcome.DENIED:
        met[ChecklistItem.PEER_TO_PEER] = False

    entries: list[ChecklistEntry] = []
    for item, ok in met.items():
        rule = ITEM_RULES[item]
        entries.append(
            ChecklistEntry(
                item=item,
                level=rule.level,
                status=ItemStatus.MET if ok else ItemStatus.MISSING,
                label=rule.label,
                hint=rule.hint,
            )
        )
    return entries


def ready_to_submit(entries: Sequence[ChecklistEntry]) -> bool:
    """Every required item is met."""
    return all(e.status is ItemStatus.MET for e in entries if e.level is ItemLevel.REQUIRED)
