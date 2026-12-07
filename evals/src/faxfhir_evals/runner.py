"""Eval runner (PLAN.md 2.8): run the pipeline over a dataset split and score it.

Modes:

* ``replay`` (CI gate, ``just eval-smoke``): reads committed recordings, no
  documents, no network, no cost. Re-runs the packet split, evidence checks,
  validators, patient matching and routing.
* ``record``: runs the full pipeline from the document files with the configured
  OCR and live model, and writes one recording per document.
* ``live``: like ``record`` without writing recordings (release runs).

The pipeline steps are the worker's own (:mod:`faxfhir_worker.steps`, the
validators and the router), so the numbers describe production code. What the
eval deliberately fixes for reproducibility:

* the validation date (:data:`EVAL_DATE`), so age checks do not drift;
* external references off: no ICD-10-CM code set and no NPPES lookup
  (``not_checked``), because CI has neither; release runs can add them later;
* a synthetic EHR built from the run's ground truth (:mod:`faxfhir_evals.ehr`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from faxfhir_core.classification import Segment
from faxfhir_core.matching import MatchDecision
from faxfhir_core.providers import FHIRAdapter, LLMProvider, OCRPage, PageImage
from faxfhir_core.routing import PacketDecision, SegmentInput, route_packet
from faxfhir_core.schemas import DocType
from faxfhir_core.state import DocumentState
from faxfhir_core.validation import validate_extraction
from faxfhir_evals.ground_truth import DocumentTruth
from faxfhir_evals.outcomes import DocumentOutcome, FieldFlag, PageOutcome, SegmentOutcome
from faxfhir_evals.recordings import EvalRecording, RecordedPage, RecordingLLM, ReplayLLM
from faxfhir_platform.ocr import CachedOCR
from faxfhir_worker.imaging import load_pages, prepare_page, to_png
from faxfhir_worker.steps import classify_packet, extract_segment, match_segment

EVAL_DATE = dt.date(2026, 12, 1)
RECEIVED_AT = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)


class Mode(StrEnum):
    REPLAY = "replay"
    RECORD = "record"
    LIVE = "live"


@dataclass(slots=True)
class Timer:
    stage_ms: dict[str, float] = field(default_factory=dict)

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        started = time.perf_counter()
        try:
            yield
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            self.stage_ms[name] = self.stage_ms.get(name, 0.0) + elapsed

    def add(self, name: str, ms: float) -> None:
        self.stage_ms[name] = self.stage_ms.get(name, 0.0) + ms


@dataclass(frozen=True, slots=True)
class PreparedInput:
    """Pages ready for the model: images (empty bytes in replay), OCR and quality flags."""

    images: tuple[PageImage, ...]
    ocr: tuple[OCRPage, ...]
    needs_refax: frozenset[int]


def content_type_for(path: Path) -> str:
    return "image/tiff" if path.suffix.lower() in (".tif", ".tiff") else "application/pdf"


def prepare_from_file(
    data: bytes, content_type: str, ocr: CachedOCR, timer: Timer
) -> tuple[PreparedInput, list[RecordedPage]]:
    """Load, prepare and OCR every page like the prepare and classify stages do."""
    with timer.stage("prepare"):
        raw_pages = load_pages(data, content_type)
    images: list[PageImage] = []
    pages: list[OCRPage] = []
    recorded: list[RecordedPage] = []
    for index, raw in enumerate(raw_pages, start=1):
        started = time.perf_counter()
        prepared = prepare_page(index, raw)
        png = to_png(prepared.image)
        prepare_ms = (time.perf_counter() - started) * 1000
        timer.add("prepare", prepare_ms)
        started = time.perf_counter()
        ocr_page = ocr.recognize(page=index, png=png)
        ocr_ms = (time.perf_counter() - started) * 1000
        timer.add("ocr", ocr_ms)
        images.append(PageImage(page=index, png=png))
        pages.append(ocr_page)
        recorded.append(
            RecordedPage.from_ocr(
                ocr_page,
                needs_refax=prepared.metrics.needs_refax,
                prepare_ms=prepare_ms,
                ocr_ms=ocr_ms,
            )
        )
    refax = frozenset(r.page_no for r in recorded if r.needs_refax)
    return PreparedInput(tuple(images), tuple(pages), refax), recorded


def prepare_from_recording(recording: EvalRecording, timer: Timer) -> PreparedInput:
    for page in recording.pages:
        timer.add("prepare", page.prepare_ms)
        timer.add("ocr", page.ocr_ms)
    return PreparedInput(
        images=tuple(PageImage(page=p.page_no, png=b"") for p in recording.pages),
        ocr=tuple(p.ocr_page() for p in recording.pages),
        needs_refax=frozenset(p.page_no for p in recording.pages if p.needs_refax),
    )


def _flags(decision: PacketDecision, segment_no: int) -> dict[str, FieldFlag]:
    for number, routed in decision.segments:
        if number == segment_no:
            return {
                a.field_path: FieldFlag(
                    confidence=a.confidence, highlight=a.highlight, reason=a.reason
                )
                for a in routed.fields
            }
    return {}


def run_pipeline(
    document_id: str,
    tier: str,
    prepared: PreparedInput,
    *,
    llm: LLMProvider,
    ehr: FHIRAdapter,
    timer: Timer,
) -> DocumentOutcome:
    """Classify, extract, validate, match and route one prepared document."""
    page_outcomes = [
        PageOutcome(page_no=p.page, doc_type=None, needs_refax=p.page in prepared.needs_refax)
        for p in prepared.images
    ]
    if prepared.needs_refax:  # the prepare stage stops here (NEEDS_ATTENTION, needs_refax)
        return DocumentOutcome(
            document_id=document_id,
            tier=tier,
            pages=tuple(page_outcomes),
            target=DocumentState.NEEDS_ATTENTION,
            reasons=("pages:needs_refax",),
            stage_ms=timer.stage_ms,
        )

    cost = 0.0
    with timer.stage("classify"):
        packet = classify_packet(llm, prepared.images, prepared.ocr)
    timer.add("classify", packet.usage.latency_ms)
    cost += packet.usage.cost_usd
    labels = {label.page: label for label in packet.labels.pages}
    page_outcomes = [
        PageOutcome(
            page_no=p.page_no,
            doc_type=labels[p.page_no].doc_type,
            confidence=labels[p.page_no].confidence,
            segment_no=packet.page_segments[p.page_no],
            needs_refax=p.needs_refax,
        )
        for p in page_outcomes
    ]
    if not packet.referral_segments:
        return DocumentOutcome(
            document_id=document_id,
            tier=tier,
            pages=tuple(page_outcomes),
            target=DocumentState.NEEDS_ATTENTION,
            reasons=("no_referral",),
            stage_ms=timer.stage_ms,
            cost_usd=cost,
        )

    ocr_by_page = {p.page: p for p in prepared.ocr}
    image_by_page = {p.page: p for p in prepared.images}
    doc_types = {n: label.doc_type for n, label in labels.items()}
    segments: list[tuple[Segment, SegmentOutcome, SegmentInput]] = []
    for segment in packet.referral_segments:
        with timer.stage("extract"):
            extracted = extract_segment(
                llm,
                [image_by_page[n] for n in segment.pages],
                {n: ocr_by_page[n] for n in segment.pages},
                {n: doc_types[n] for n in segment.pages},
            )
        timer.add("extract", extracted.usage.latency_ms)
        cost += extracted.usage.cost_usd
        with timer.stage("validate"):
            fields = validate_extraction(
                extracted.result,
                ocr_pages={n: ocr_by_page[n] for n in segment.pages},
                today=EVAL_DATE,
            )
        with timer.stage("match"):
            matched = match_segment(ehr, extracted.result)
        best = matched.result.best if matched.result else None
        outcome = SegmentOutcome(
            segment_no=segment.number,
            pages=segment.pages,
            result=extracted.result,
            match_decision=matched.decision,
            match_fhir_id=best.fhir_id
            if best and matched.decision is MatchDecision.EXISTING
            else None,
        )
        routing_input = SegmentInput(
            segment_no=segment.number,
            fields=fields,
            priority=extracted.result.referral.priority.value,
            match_decision=matched.decision,
        )
        segments.append((segment, outcome, routing_input))

    referral_confidences = [
        label.confidence for label in labels.values() if label.doc_type is DocType.REFERRAL_FORM
    ]
    with timer.stage("route"):
        decision = route_packet(
            [s[2] for s in segments],
            received_at=RECEIVED_AT,
            classification_confidence=min(referral_confidences, default=None),
            needs_refax=False,
        )
    return DocumentOutcome(
        document_id=document_id,
        tier=tier,
        pages=tuple(page_outcomes),
        segments=tuple(
            outcome.model_copy(update={"fields": _flags(decision, outcome.segment_no)})
            for _, outcome, _ in segments
        ),
        target=decision.target,
        reasons=decision.reasons,
        stage_ms=timer.stage_ms,
        cost_usd=cost,
    )


# --------------------------------------------------------------------------- per document


def replay_document(recording: EvalRecording, *, ehr: FHIRAdapter) -> DocumentOutcome:
    timer = Timer()
    try:
        prepared = prepare_from_recording(recording, timer)
        return run_pipeline(
            recording.document_id,
            recording.tier,
            prepared,
            llm=ReplayLLM(recording),
            ehr=ehr,
            timer=timer,
        )
    except Exception as exc:
        return DocumentOutcome.failed(recording.document_id, recording.tier, exc)


def record_document(
    path: Path,
    truth: DocumentTruth,
    *,
    ocr: CachedOCR,
    llm: LLMProvider,
    ehr: FHIRAdapter,
) -> tuple[DocumentOutcome, EvalRecording]:
    data = path.read_bytes()
    recording = EvalRecording(
        document_id=truth.document_id,
        tier=truth.tier,
        document_sha256=hashlib.sha256(data).hexdigest(),
        truth=truth,
    )
    timer = Timer()
    try:
        prepared, pages = prepare_from_file(data, content_type_for(path), ocr, timer)
        recording.pages = pages
        outcome = run_pipeline(
            truth.document_id,
            truth.tier,
            prepared,
            llm=RecordingLLM(llm, recording),
            ehr=ehr,
            timer=timer,
        )
    except Exception as exc:
        outcome = DocumentOutcome.failed(truth.document_id, truth.tier, exc)
    return outcome, recording


ProgressFn = Callable[[str], None]


def run_all(
    items: Sequence[tuple[DocumentTruth, Callable[[], DocumentOutcome]]],
    progress: ProgressFn | None = None,
) -> list[tuple[DocumentTruth, DocumentOutcome]]:
    results: list[tuple[DocumentTruth, DocumentOutcome]] = []
    for index, (truth, run) in enumerate(items, start=1):
        outcome = run()
        if progress is not None:
            status = outcome.error or (outcome.target.value if outcome.target else "?")
            progress(f"[{index}/{len(items)}] {truth.document_id}: {status}")
        results.append((truth, outcome))
    return results
