"""Model-facing extraction schema and the evidence checks that turn it into a result (F4).

The model fills :class:`ReferralDraft`: every field is required and nullable,
with no defaults, so it works with strict structured output. The model never
produces the stored :class:`~faxfhir_core.schemas.ExtractionResult` directly.
:func:`draft_to_result` does that deterministically:

* **Evidence page check.** A value whose evidence page is outside the referral's
  pages is dropped (evidence or nothing).
* **Grounding.** The quoted ``raw_text`` is searched in the OCR words of that
  page. When found, the box comes from OCR (accurate coordinates) and the field
  is grounded. When not found, the model's box is kept if valid and the
  confidence is multiplied by :data:`UNGROUNDED_FACTOR`; with no valid box the
  value is dropped.
* **Member ID.** A look-alike character is corrected when the payer's format decides it
  (:func:`~faxfhir_core.reference.payers.repair_member_id`). The quote keeps what was read,
  and the validators highlight every value that differs from its quote.
* **Typing.** Dates must be ISO ``YYYY-MM-DD``; sex and priority must be enum
  values. Anything else becomes "not found" rather than a guess.
* ``attachments`` come from the page labels and ``missing`` from the critical
  field list, never from the model.

Pure functions only: no I/O, so the eval runner uses exactly the same code.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from faxfhir_core.providers import OCRPage, OCRWord
from faxfhir_core.reference.payers import normalize_payer, repair_member_id
from faxfhir_core.schemas.extraction import (
    CRITICAL_FIELD_PATHS,
    Address,
    Attachment,
    BoundingBox,
    CoverageExtraction,
    DocType,
    Evidence,
    Extracted,
    ExtractionResult,
    MissingItem,
    PatientExtraction,
    Priority,
    ReferralExtraction,
    ReferrerExtraction,
    Sex,
)

PROMPT_ID = "extract_referral"
PROMPT_VERSION = "v1"
UNGROUNDED_FACTOR = 0.6
MATCH_THRESHOLD = 0.85
MISSING_RULE = "critical field required (PRD section 7)"


class _Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BoxDraft(_Draft):
    x0: float
    y0: float
    x1: float
    y1: float


class FieldDraft(_Draft):
    value: str | None = Field(description="Value as written, or null when not on the pages")
    confidence: float = Field(description="0.0 to 1.0")
    page: int | None = Field(description="Page number the value was read from")
    raw_text: str | None = Field(description="Exact text on the page the value came from")
    bbox: BoxDraft | None = Field(description="Approximate box, normalized 0 to 1, origin top-left")


class AddressDraft(_Draft):
    line: FieldDraft
    city: FieldDraft
    state: FieldDraft
    postal_code: FieldDraft


class PatientDraft(_Draft):
    given_name: FieldDraft
    family_name: FieldDraft
    birth_date: FieldDraft = Field(description="ISO YYYY-MM-DD")
    sex: FieldDraft = Field(description="male, female, other or unknown")
    phone: FieldDraft
    address: AddressDraft


class CoverageDraft(_Draft):
    payer_name: FieldDraft
    member_id: FieldDraft
    group_number: FieldDraft


class ReferrerDraft(_Draft):
    name: FieldDraft
    npi: FieldDraft
    practice: FieldDraft
    phone: FieldDraft
    fax: FieldDraft


class ReferralDraftSection(_Draft):
    specialty: FieldDraft
    service: FieldDraft
    reason_text: FieldDraft
    reason_icd10: list[FieldDraft]
    priority: FieldDraft = Field(description="routine, urgent or stat, only if written")


class ReferralDraft(_Draft):
    """What the model returns for one referral segment."""

    patient: PatientDraft
    coverage: CoverageDraft
    referrer: ReferrerDraft
    referral: ReferralDraftSection


# ----------------------------------------------------------------------- grounding


_NON_ALNUM = re.compile(r"[^0-9a-z]+")


def _norm(text: str) -> str:
    return _NON_ALNUM.sub("", text.casefold())


@dataclass(frozen=True, slots=True)
class Grounding:
    bbox: BoundingBox
    score: float


def _can_win(bound: float, best: tuple[float, int, int] | None) -> bool:
    return bound >= MATCH_THRESHOLD and (best is None or bound > best[0])


def ground(raw_text: str, words: Sequence[OCRWord]) -> Grounding | None:
    """Find the run of OCR words that best matches ``raw_text``.

    Compares normalized text (case and punctuation ignored) of every window of
    consecutive words with a similar length. Returns the union box of the best
    window when its similarity reaches :data:`MATCH_THRESHOLD`.
    """
    target = _norm(raw_text)
    if not target or not words:
        return None
    normed = [_norm(w.text) for w in words]
    best: tuple[float, int, int] | None = None
    n_target_tokens = max(1, len(raw_text.split()))
    max_window = n_target_tokens + 2
    for start in range(len(words)):
        joined = ""
        for end in range(start, min(len(words), start + max_window)):
            joined += normed[end]
            if not joined:
                continue
            if len(joined) > 2 * len(target) + 4:
                break
            # The exact ratio is slow. Its upper bounds are cheap, and a window that cannot
            # beat the best one so far, or reach the threshold, cannot change the answer.
            matcher = SequenceMatcher(None, target, joined)
            if not _can_win(matcher.real_quick_ratio(), best):
                continue
            if not _can_win(matcher.quick_ratio(), best):
                continue
            score = matcher.ratio()
            if best is None or score > best[0]:
                best = (score, start, end)
    if best is None or best[0] < MATCH_THRESHOLD:
        return None
    _, start, end = best
    span = words[start : end + 1]
    box = BoundingBox(
        x0=min(w.bbox[0] for w in span),
        y0=min(w.bbox[1] for w in span),
        x1=max(w.bbox[2] for w in span),
        y1=max(w.bbox[3] for w in span),
    )
    return Grounding(bbox=box, score=round(best[0], 4))


def _model_box(box: BoxDraft | None) -> BoundingBox | None:
    if box is None:
        return None
    if not all(0.0 <= v <= 1.0 for v in (box.x0, box.y0, box.x1, box.y1)):
        return None
    if box.x1 <= box.x0 or box.y1 <= box.y0:
        return None
    return BoundingBox(x0=box.x0, y0=box.y0, x1=box.x1, y1=box.y1)


@dataclass(frozen=True, slots=True)
class FieldCheck:
    """Why a field ended up as it did. Counts only; no values."""

    path: str
    outcome: str  # empty | grounded | ungrounded | dropped_page | dropped_box | dropped_type


class _Converter:
    def __init__(self, pages: Mapping[int, OCRPage]) -> None:
        self.pages = pages
        self.checks: list[FieldCheck] = []

    def field[T](self, path: str, draft: FieldDraft, parse: Any = None) -> Extracted[T]:
        if draft.value is None or not draft.value.strip():
            self.checks.append(FieldCheck(path, "empty"))
            return Extracted[T]()
        if draft.page is None or draft.page not in self.pages:
            self.checks.append(FieldCheck(path, "dropped_page"))
            return Extracted[T]()
        value: Any = draft.value.strip()
        if parse is not None:
            value = parse(value)
            if value is None:
                self.checks.append(FieldCheck(path, "dropped_type"))
                return Extracted[T]()
        raw = (draft.raw_text or draft.value).strip()
        confidence = min(max(draft.confidence, 0.0), 1.0)
        found = ground(raw, self.pages[draft.page].words)
        if found is not None:
            box = found.bbox
            self.checks.append(FieldCheck(path, "grounded"))
        else:
            model_box = _model_box(draft.bbox)
            if model_box is None:
                self.checks.append(FieldCheck(path, "dropped_box"))
                return Extracted[T]()
            box = model_box
            confidence *= UNGROUNDED_FACTOR
            self.checks.append(FieldCheck(path, "ungrounded"))
        return Extracted[T](
            value=value,
            confidence=round(confidence, 4),
            evidence=Evidence(page=draft.page, bbox=box, raw_text=raw),
        )


def _iso_date(text: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def _enum[E: StrEnum](kind: type[E]) -> Any:
    def parse(text: str) -> E | None:
        try:
            return kind(text.strip().lower())
        except ValueError:
            return None

    return parse


def attachments_from_labels(labels: Mapping[int, DocType]) -> tuple[Attachment, ...]:
    """Contiguous runs of non-referral page types inside the segment."""
    runs: list[Attachment] = []
    for page in sorted(labels):
        kind = labels[page]
        if kind is DocType.REFERRAL_FORM:
            continue
        if runs and runs[-1].doc_type is kind and runs[-1].last_page == page - 1:
            runs[-1] = Attachment(doc_type=kind, first_page=runs[-1].first_page, last_page=page)
        else:
            runs.append(Attachment(doc_type=kind, first_page=page, last_page=page))
    return tuple(runs)


def _value_at(result: ExtractionResult, path: str) -> object:
    node: object = result
    for part in path.split("."):
        node = getattr(node, part)
    if not isinstance(node, Extracted):
        raise TypeError(f"{path} is not an extracted field")
    return node.value


def _icd_codes(c: _Converter, drafts: Sequence[FieldDraft]) -> tuple[Extracted[str], ...]:
    codes: list[Extracted[str]] = []
    for d in drafts:
        code: Extracted[str] = c.field("referral.reason_icd10", d)
        if code.value is not None:
            codes.append(code)
    return tuple(codes)


def _repaired_coverage(coverage: CoverageExtraction) -> CoverageExtraction:
    payer = normalize_payer(coverage.payer_name.value or "")
    member_id = coverage.member_id
    if payer is None or member_id.value is None:
        return coverage
    repaired = repair_member_id(member_id.value, payer.member_id_pattern)
    if repaired is None:
        return coverage
    field = member_id.model_copy(update={"value": repaired})
    return coverage.model_copy(update={"member_id": field})


def draft_to_result(
    draft: ReferralDraft,
    *,
    ocr_pages: Mapping[int, OCRPage],
    page_labels: Mapping[int, DocType],
) -> tuple[ExtractionResult, list[FieldCheck]]:
    """Apply the evidence checks. ``ocr_pages`` and ``page_labels`` cover the segment only."""
    c = _Converter(ocr_pages)
    p, cov, ref, rl = draft.patient, draft.coverage, draft.referrer, draft.referral
    result = ExtractionResult(
        patient=PatientExtraction(
            given_name=c.field("patient.given_name", p.given_name),
            family_name=c.field("patient.family_name", p.family_name),
            birth_date=c.field("patient.birth_date", p.birth_date, _iso_date),
            sex=c.field("patient.sex", p.sex, _enum(Sex)),
            phone=c.field("patient.phone", p.phone),
            address=Address(
                line=c.field("patient.address.line", p.address.line),
                city=c.field("patient.address.city", p.address.city),
                state=c.field("patient.address.state", p.address.state),
                postal_code=c.field("patient.address.postal_code", p.address.postal_code),
            ),
        ),
        coverage=_repaired_coverage(
            CoverageExtraction(
                payer_name=c.field("coverage.payer_name", cov.payer_name),
                member_id=c.field("coverage.member_id", cov.member_id),
                group_number=c.field("coverage.group_number", cov.group_number),
            )
        ),
        referrer=ReferrerExtraction(
            name=c.field("referrer.name", ref.name),
            npi=c.field("referrer.npi", ref.npi),
            practice=c.field("referrer.practice", ref.practice),
            phone=c.field("referrer.phone", ref.phone),
            fax=c.field("referrer.fax", ref.fax),
        ),
        referral=ReferralExtraction(
            specialty=c.field("referral.specialty", rl.specialty),
            service=c.field("referral.service", rl.service),
            reason_text=c.field("referral.reason_text", rl.reason_text),
            reason_icd10=_icd_codes(c, rl.reason_icd10),
            priority=c.field("referral.priority", rl.priority, _enum(Priority)),
        ),
        attachments=attachments_from_labels(page_labels),
    )
    missing = tuple(
        MissingItem(field_path=path, rule=MISSING_RULE)
        for path in CRITICAL_FIELD_PATHS
        if _value_at(result, path) is None
    )
    return result.model_copy(update={"missing": missing}), c.checks
