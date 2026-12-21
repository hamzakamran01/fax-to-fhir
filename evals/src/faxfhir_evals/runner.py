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
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from faxfhir_core.classification import Segment
from faxfhir_core.matching import MatchDecision
from faxfhir_core.providers import FHIRAdapter, LLMProvider, LLMUsage, OCRPage, PageImage
from faxfhir_core.routing import PacketDecision, SegmentInput, route_packet
from faxfhir_core.schemas import DocType
from faxfhir_core.second_read import PROMPT_ID as SECOND_READ_PROMPT_ID
from faxfhir_core.state import DocumentState
from faxfhir_core.validation import validate_extraction
from faxfhir_evals.ground_truth import DocumentTruth
from faxfhir_evals.outcomes import DocumentOutcome, FieldFlag, PageOutcome, SegmentOutcome
from faxfhir_evals.recordings import EvalRecording, RecordedPage, RecordingLLM, ReplayLLM
from faxfhir_platform.ocr import CachedOCR
from faxfhir_worker.imaging import load_pages, prepare_page, to_png
from faxfhir_worker.steps import (
    classify_packet,
    extract_segment,
    illegible_pages,
    match_segment,
    refax_needed,
)

EVAL_DATE = dt.date(2026, 12, 1)
RECEIVED_AT = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC)


_PDFIUM = threading.Lock()
"""pdfium is not thread-safe; documents are decoded one at a time."""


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

    def at_least(self, name: str, ms: float) -> None:
        """A replayed or cached answer returns at once; count the latency of the original call.

        A live call already spent that time inside the stage, so it is not added again.
        """
        self.stage_ms[name] = max(self.stage_ms.get(name, 0.0), ms)


@dataclass(frozen=True, slots=True)
class PreparedInput:
    """Pages ready for the model: images (empty bytes in replay), OCR and quality flags."""

    images: tuple[PageImage, ...]
    ocr: tuple[OCRPage, ...]
    needs_refax: frozenset[int]
    unreadable: bool = False
    """No page can be read: the prepare stage stops and asks for a new fax."""


def content_type_for(path: Path) -> str:
    return "image/tiff" if path.suffix.lower() in (".tif", ".tiff") else "application/pdf"


def timed_ocr(ocr: CachedOCR, page: int, png: bytes) -> tuple[OCRPage, float]:
    """OCR one page and how long the engine took.

    A cache hit reports the time of the run that filled the cache, stored next to
    it, so a resumed run does not publish a latency the pipeline cannot reach.
    """
    timing_key = f"{ocr.key_for(png)}.ms"
    misses = ocr.misses
    started = time.perf_counter()
    result = ocr.recognize(page=page, png=png)
    elapsed = (time.perf_counter() - started) * 1000
    if ocr.misses == misses and ocr.store.exists(key=timing_key):
        return result, float(ocr.store.get(key=timing_key))
    ocr.store.put(key=timing_key, data=f"{elapsed:.3f}".encode(), content_type="text/plain")
    return result, elapsed


def prepare_from_file(
    data: bytes, content_type: str, ocr: CachedOCR, timer: Timer
) -> tuple[PreparedInput, list[RecordedPage]]:
    """Load, prepare and OCR every page like the prepare and classify stages do."""
    with _PDFIUM, timer.stage("prepare"):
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
        ocr_page, ocr_ms = timed_ocr(ocr, index, png)
        timer.add("ocr", ocr_ms)
        images.append(PageImage(page=index, png=png))
        pages.append(ocr_page)
        recorded.append(
            RecordedPage.from_ocr(
                ocr_page,
                needs_refax=prepared.metrics.needs_refax,
                blank=prepared.metrics.blank,
                prepare_ms=prepare_ms,
                ocr_ms=ocr_ms,
            )
        )
    refax, unreadable = _refax(recorded)
    return PreparedInput(tuple(images), tuple(pages), refax, unreadable), recorded


def _refax(pages: Sequence[RecordedPage]) -> tuple[frozenset[int], bool]:
    flagged = frozenset(p.page_no for p in pages if p.needs_refax)
    return flagged, refax_needed([p.needs_refax for p in pages if not p.blank])


def prepare_from_recording(recording: EvalRecording, timer: Timer) -> PreparedInput:
    for page in recording.pages:
        timer.add("prepare", page.prepare_ms)
        timer.add("ocr", page.ocr_ms)
    refax, unreadable = _refax(recording.pages)
    return PreparedInput(
        images=tuple(PageImage(page=p.page_no, png=b"") for p in recording.pages),
        ocr=tuple(p.ocr_page() for p in recording.pages),
        needs_refax=refax,
        unreadable=unreadable,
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


def _usage_totals(usages: Sequence[LLMUsage]) -> dict[str, Any]:
    return {
        "cost_usd": sum(u.cost_usd for u in usages),
        "input_tokens": sum(u.input_tokens for u in usages),
        "output_tokens": sum(u.output_tokens for u in usages),
    }


def run_pipeline(
    document_id: str,
    tier: str,
    prepared: PreparedInput,
    *,
    llm: LLMProvider,
    ehr: FHIRAdapter,
    timer: Timer,
    second_read: bool = False,
) -> DocumentOutcome:
    """Classify, extract, validate, match and route one prepared document."""
    page_outcomes = [
        PageOutcome(page_no=p.page, doc_type=None, needs_refax=p.page in prepared.needs_refax)
        for p in prepared.images
    ]
    if prepared.unreadable:  # the prepare stage stops here (NEEDS_ATTENTION, needs_refax)
        return DocumentOutcome(
            document_id=document_id,
            tier=tier,
            pages=tuple(page_outcomes),
            target=DocumentState.NEEDS_ATTENTION,
            reasons=("pages:needs_refax",),
            stage_ms=timer.stage_ms,
        )

    with timer.stage("classify"):
        packet = classify_packet(llm, prepared.images, prepared.ocr)
    timer.at_least("classify", packet.usage.latency_ms)
    illegible = illegible_pages(packet, prepared.ocr)
    usages = [packet.usage]
    labels = {label.page: label for label in packet.labels.pages}
    page_outcomes = [
        PageOutcome(
            page_no=p.page_no,
            doc_type=labels[p.page_no].doc_type,
            confidence=labels[p.page_no].confidence,
            segment_no=packet.page_segments[p.page_no],
            needs_refax=p.needs_refax or p.page_no in illegible,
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
            **_usage_totals(usages),
        )

    ocr_by_page = {p.page: p for p in prepared.ocr}
    image_by_page = {p.page: p for p in prepared.images}
    doc_types = {n: label.doc_type for n, label in labels.items()}
    segments: list[tuple[Segment, SegmentOutcome, SegmentInput]] = []
    for segment in packet.referral_segments:
        extract_timer = Timer()
        with extract_timer.stage("extract"):
            extracted = extract_segment(
                llm,
                [image_by_page[n] for n in segment.pages],
                {n: ocr_by_page[n] for n in segment.pages},
                {n: doc_types[n] for n in segment.pages},
                second_read=second_read,
            )
        extract_timer.at_least("extract", extracted.usage.latency_ms)
        timer.add("extract", extract_timer.stage_ms["extract"])
        usages.append(extracted.usage)
        with timer.stage("validate"):
            fields = validate_extraction(
                extracted.result,
                ocr_pages={n: ocr_by_page[n] for n in segment.pages},
                today=EVAL_DATE,
                second_read=extracted.second_read,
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
            needs_refax=bool(illegible or prepared.needs_refax),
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
        **_usage_totals(usages),
    )


# --------------------------------------------------------------------------- per document


def replay_document(recording: EvalRecording, *, ehr: FHIRAdapter) -> DocumentOutcome:
    timer = Timer()
    try:
        prepared = prepare_from_recording(recording, timer)
        outcome = run_pipeline(
            recording.document_id,
            recording.tier,
            prepared,
            llm=ReplayLLM(recording),
            ehr=ehr,
            timer=timer,
            second_read=recording.has_prompt(SECOND_READ_PROMPT_ID),
        )
    except Exception as exc:
        outcome = DocumentOutcome.failed(recording.document_id, recording.tier, exc)
    return outcome.model_copy(update={"profile": recording.profile})


def record_document(
    path: Path,
    truth: DocumentTruth,
    *,
    ocr: CachedOCR,
    llm: LLMProvider,
    ehr: FHIRAdapter,
    profile: str = "",
    second_read: bool = False,
) -> tuple[DocumentOutcome, EvalRecording]:
    data = path.read_bytes()
    recording = EvalRecording(
        document_id=truth.document_id,
        tier=truth.tier,
        profile=profile,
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
            second_read=second_read,
        )
    except Exception as exc:
        outcome = DocumentOutcome.failed(truth.document_id, truth.tier, exc)
    return outcome.model_copy(update={"profile": profile}), recording


ProgressFn = Callable[[str], None]


def run_all(
    items: Sequence[tuple[DocumentTruth, Callable[[], DocumentOutcome]]],
    progress: ProgressFn | None = None,
    *,
    workers: int = 1,
) -> list[tuple[DocumentTruth, DocumentOutcome]]:
    """Run every document with a bounded pool. Results keep the input order."""
    outcomes: dict[int, DocumentOutcome] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(run): index for index, (_, run) in enumerate(items)}
        for done, future in enumerate(as_completed(futures), start=1):
            index = futures[future]
            outcome = outcomes[index] = future.result()
            if progress is not None:
                status = outcome.error or (outcome.target.value if outcome.target else "?")
                progress(f"[{done}/{len(items)}] {items[index][0].document_id}: {status}")
    return [(truth, outcomes[index]) for index, (truth, _) in enumerate(items)]
