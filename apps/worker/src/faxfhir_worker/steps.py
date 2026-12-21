"""Pipeline steps shared by the worker stages and the eval runner.

Each step is the decision-making core of a stage without persistence: it takes
page images, OCR and providers, and returns a typed result. The stages add
locking, storage, state transitions and audit around them; the eval runner
(``faxfhir_evals.runner``) calls the same functions, so what the eval measures is
what production runs.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from faxfhir_core.classification import PROMPT_ID as CLASSIFY_PROMPT_ID
from faxfhir_core.classification import PROMPT_VERSION as CLASSIFY_PROMPT_VERSION
from faxfhir_core.classification import PacketClassification, Segment, split_packet
from faxfhir_core.extraction_draft import PROMPT_ID as EXTRACT_PROMPT_ID
from faxfhir_core.extraction_draft import PROMPT_VERSION as EXTRACT_PROMPT_VERSION
from faxfhir_core.extraction_draft import FieldCheck, ReferralDraft, draft_to_result
from faxfhir_core.legibility import is_legible
from faxfhir_core.masking import is_masked
from faxfhir_core.matching import MatchDecision, MatchResult, match_patient
from faxfhir_core.patient_search import (
    SearchOutcome,
    candidate_queries,
    facts_from_extraction,
    is_searchable,
    merge_search_pages,
)
from faxfhir_core.providers import FHIRAdapter, LLMProvider, LLMUsage, OCRPage, PageImage
from faxfhir_core.schemas import DocType, ExtractionResult
from faxfhir_core.second_read import PROMPT_ID as SECOND_READ_PROMPT_ID
from faxfhir_core.second_read import PROMPT_VERSION as SECOND_READ_PROMPT_VERSION
from faxfhir_core.second_read import IdentifierRead, SecondRead, compare_reads, nothing_read
from faxfhir_platform.llm import LLMOutputError, LLMRefusalError
from faxfhir_worker.imaging import black_out


def refax_needed(flags: Sequence[bool]) -> bool:
    """True if no page can be read. ``flags`` is ``needs_refax`` of every page with content.

    One weak page does not stop the others: it stays flagged, is read as well as possible,
    and routing sends the document to a person (``pages:needs_refax``).
    """
    return bool(flags) and all(flags)


def without_ssn(images: Sequence[PageImage], ocr_pages: Mapping[int, OCRPage]) -> list[PageImage]:
    """The page images with every masked SSN blacked out. Untouched pages keep their bytes."""
    out: list[PageImage] = []
    for image in images:
        boxes = [w.bbox for w in ocr_pages[image.page].words if is_masked(w)]
        out.append(replace(image, png=black_out(image.png, boxes)) if boxes else image)
    return out


def ocr_text(pages: Sequence[OCRPage]) -> str:
    """Plain text for the model, one block per page, words in engine reading order."""
    return "\n\n".join(
        f"--- page {p.page} ---\n" + " ".join(w.text for w in p.words) for p in pages
    )


# --------------------------------------------------------------------------- classify


@dataclass(frozen=True, slots=True)
class ClassifiedPacket:
    labels: PacketClassification
    segments: tuple[Segment, ...]
    page_segments: Mapping[int, int | None]
    """Page number to segment number (None for cover sheets and junk)."""
    usage: LLMUsage

    @property
    def referral_segments(self) -> tuple[Segment, ...]:
        return tuple(s for s in self.segments if s.is_referral)


def classify_packet(
    llm: LLMProvider, images: Sequence[PageImage], ocr_pages: Sequence[OCRPage]
) -> ClassifiedPacket:
    """Label every page with one model call and split the packet deterministically."""
    result, usage = llm.extract(
        prompt_id=CLASSIFY_PROMPT_ID,
        prompt_version=CLASSIFY_PROMPT_VERSION,
        pages=without_ssn(images, {p.page: p for p in ocr_pages}),
        ocr_text=ocr_text(ocr_pages),
        output_schema=PacketClassification,
    )
    if len(result.pages) != len(images):
        raise LLMOutputError("label count does not match page count")
    segments, page_map = split_packet(result.pages)
    return ClassifiedPacket(
        labels=result, segments=tuple(segments), page_segments=page_map, usage=usage
    )


def illegible_pages(packet: ClassifiedPacket, ocr_pages: Sequence[OCRPage]) -> frozenset[int]:
    """Referral form pages that should be faxed again (:mod:`faxfhir_core.legibility`).

    Other page types (an insurance card photo, a lab chart) may have little text by nature.
    """
    forms = {p.page for p in packet.labels.pages if p.doc_type is DocType.REFERRAL_FORM}
    return frozenset(p.page for p in ocr_pages if p.page in forms and not is_legible(p))


# --------------------------------------------------------------------------- extract


@dataclass(frozen=True, slots=True)
class ExtractedSegment:
    result: ExtractionResult
    checks: tuple[FieldCheck, ...]
    usage: LLMUsage
    """Tokens, cost and latency of every call made for the segment."""
    second_read: Mapping[str, SecondRead] | None = None
    """Verdicts of the independent second read (ADR 0024); None when it is off."""

    @property
    def outcome_counts(self) -> dict[str, int]:
        return dict(Counter(c.outcome for c in self.checks))


def extract_segment(
    llm: LLMProvider,
    images: Sequence[PageImage],
    ocr_pages: Mapping[int, OCRPage],
    page_labels: Mapping[int, DocType],
    *,
    second_read: bool = False,
) -> ExtractedSegment:
    """One model call for a referral segment, then the deterministic evidence checks.

    ``images``, ``ocr_pages`` and ``page_labels`` cover the segment's pages only.
    ``second_read`` adds a small call that sees the images and nothing else.
    """
    images = without_ssn(images, ocr_pages)
    draft, usage = llm.extract(
        prompt_id=EXTRACT_PROMPT_ID,
        prompt_version=EXTRACT_PROMPT_VERSION,
        pages=images,
        ocr_text=ocr_text([ocr_pages[i.page] for i in images]),
        output_schema=ReferralDraft,
    )
    result, checks = draft_to_result(draft, ocr_pages=ocr_pages, page_labels=page_labels)
    if not second_read:
        return ExtractedSegment(result=result, checks=tuple(checks), usage=usage)
    try:
        read, extra = llm.extract(
            prompt_id=SECOND_READ_PROMPT_ID,
            prompt_version=SECOND_READ_PROMPT_VERSION,
            pages=images,
            ocr_text="",  # the whole point: nothing to copy from
            output_schema=IdentifierRead,
        )
    except (LLMRefusalError, LLMOutputError):
        # A retry would pay for the good extraction again and could end in the dead-letter
        # queue. Nothing is confirmed, which the stored verdicts say. Outages still retry.
        read, extra = nothing_read(), LLMUsage(usage.model, 0, 0, 0.0, 0)
    return ExtractedSegment(
        result=result,
        checks=tuple(checks),
        usage=replace(
            usage,
            input_tokens=usage.input_tokens + extra.input_tokens,
            output_tokens=usage.output_tokens + extra.output_tokens,
            cost_usd=usage.cost_usd + extra.cost_usd,
            latency_ms=usage.latency_ms + extra.latency_ms,
        ),
        second_read=compare_reads(result, read),
    )


# --------------------------------------------------------------------------- match


@dataclass(frozen=True, slots=True)
class SegmentMatch:
    decision: MatchDecision
    result: MatchResult | None
    """None when the facts were insufficient to search."""
    search: SearchOutcome | None


def match_segment(fhir: FHIRAdapter, result: ExtractionResult) -> SegmentMatch:
    """Search the EHR for candidates and score them. Read-only."""
    facts = facts_from_extraction(result)
    if not is_searchable(facts):
        return SegmentMatch(MatchDecision.INSUFFICIENT_DATA, None, None)
    pages = [list(fhir.search("Patient", q)) for q in candidate_queries(facts)]
    outcome = merge_search_pages(
        pages, query_member_id=facts.member_id, query_phone=facts.phone_e164
    )
    matched = match_patient(facts, outcome.candidates)
    return SegmentMatch(matched.decision, matched, outcome)
