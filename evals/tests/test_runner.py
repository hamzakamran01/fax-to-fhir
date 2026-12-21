"""Eval runner end to end without network: record a synthetic document, replay it, gate it."""

from __future__ import annotations

import io
import json
import time
from collections.abc import Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from pydantic import BaseModel

from faxfhir_core.classification import PacketClassification, PageLabel
from faxfhir_core.extraction_draft import ReferralDraft
from faxfhir_core.matching import MatchDecision
from faxfhir_core.providers import LLMUsage, OCRPage, OCRWord, PageImage
from faxfhir_core.schemas import DocType
from faxfhir_core.second_read import SECOND_READ_FIELDS, IdentifierRead
from faxfhir_evals.cli import main
from faxfhir_evals.ehr import InMemoryEHR, build_ehr, is_withheld
from faxfhir_evals.ground_truth import DocumentTruth, PageTruth, ReferralCase
from faxfhir_evals.metrics import compute_metrics, truth_values
from faxfhir_evals.outcomes import DocumentOutcome
from faxfhir_evals.recordings import EvalRecording, ReplayLLM, recording_path
from faxfhir_evals.runner import (
    Timer,
    prepare_from_recording,
    record_document,
    replay_document,
    run_all,
    run_pipeline,
    timed_ocr,
)
from faxfhir_platform.ocr import CachedOCR
from faxfhir_platform.storage import InMemoryObjectStore

from .sample_cases import INSURED

KNOWN_ID = next(f"synthea-{n}" for n in range(100) if not is_withheld(f"synthea-{n}"))
CASE = INSURED.model_copy(update={"synthea_patient_id": KNOWN_ID})


def truth_for(case: ReferralCase, document_id: str = "doc-t-1") -> DocumentTruth:
    return DocumentTruth(
        document_id=document_id,
        tier="clean",
        layout="boxed_form",
        seed=1,
        pages=(PageTruth(page_no=1, doc_type=DocType.REFERRAL_FORM, case_id=case.case_id),),
        cases=(case,),
    )


def pdf_bytes() -> bytes:
    page = Image.new("L", (1700, 2200), 255)
    draw = ImageDraw.Draw(page)
    for y in range(150, 2000, 55):
        draw.rectangle([120, y, 1500, y + 22], fill=20)
    buffer = io.BytesIO()
    page.convert("RGB").save(buffer, format="PDF", resolution=200)
    return buffer.getvalue()


class TruthOCR:
    """OCR that 'reads' every value of the case, so evidence checks can ground them."""

    name = "truth-ocr"
    version = "1"

    def __init__(self, case: ReferralCase) -> None:
        values = [v for v in truth_values(case).values() if v]
        self.tokens = [t for v in values for t in v.replace(",", " , ").split()]

    def recognize(self, *, page: int, png: bytes) -> OCRPage:
        words = [
            OCRWord(
                token,
                0.95,
                (
                    0.01 * (i % 90),
                    0.02 * (i // 90),
                    0.01 * (i % 90) + 0.009,
                    0.02 * (i // 90) + 0.01,
                ),
            )
            for i, token in enumerate(self.tokens)
        ]
        return OCRPage(page, words, self.name, self.version)


class OracleLLM:
    """Answers from the ground truth: a perfect model, to test the harness itself."""

    name = "oracle"

    def __init__(self, case: ReferralCase) -> None:
        self.case = case
        self.calls = 0
        self.second_read_errors: dict[str, str] = {}

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        self.calls += 1
        usage = LLMUsage("oracle-1", 100, 20, 0.002, 1500)
        if output_schema is PacketClassification:
            labels = [
                PageLabel(
                    page=p.page,
                    doc_type=DocType.REFERRAL_FORM,
                    confidence=0.99,
                    starts_new_document=True,
                )
                for p in pages
            ]
            return output_schema.model_validate(
                PacketClassification(pages=labels).model_dump()
            ), usage
        if output_schema is IdentifierRead:
            assert ocr_text == ""
            values = truth_values(self.case)
            answer = {name: values.get(path) for path, name in SECOND_READ_FIELDS.items()}
            return output_schema.model_validate(answer | self.second_read_errors), usage
        assert output_schema is ReferralDraft
        return output_schema.model_validate(self._draft(pages[0].page)), usage

    def _draft(self, page: int) -> dict[str, Any]:
        values = truth_values(self.case)

        def f(path: str) -> dict[str, Any]:
            v = values.get(path)
            return {
                "value": v,
                "confidence": 0.97 if v else 0.0,
                "page": page if v else None,
                "raw_text": v,
                "bbox": None,
            }

        return {
            "patient": {
                "given_name": f("patient.given_name"),
                "family_name": f("patient.family_name"),
                "birth_date": f("patient.birth_date"),
                "sex": f("patient.sex"),
                "phone": f("patient.phone"),
                "address": {
                    "line": f("patient.address.line"),
                    "city": f("patient.address.city"),
                    "state": f("patient.address.state"),
                    "postal_code": f("patient.address.postal_code"),
                },
            },
            "coverage": {
                "payer_name": f("coverage.payer_name"),
                "member_id": f("coverage.member_id"),
                "group_number": f("coverage.group_number"),
            },
            "referrer": {
                "name": f("referrer.name"),
                "npi": f("referrer.npi"),
                "practice": f("referrer.practice"),
                "phone": f("referrer.phone"),
                "fax": f("referrer.fax"),
            },
            "referral": {
                "specialty": f("referral.specialty"),
                "service": f("referral.service"),
                "reason_text": f("referral.reason_text"),
                "reason_icd10": [
                    {"value": c, "confidence": 0.97, "page": page, "raw_text": c, "bbox": None}
                    for c in self.case.referral.reason_icd10
                ],
                "priority": f("referral.priority"),
            },
        }


def test_second_read_is_recorded_replayed_and_flags_a_difference(tmp_path: Path) -> None:
    document = tmp_path / "doc-t-1.pdf"
    document.write_bytes(pdf_bytes())
    model = OracleLLM(CASE)
    model.second_read_errors = {"member_id": "000000000"}
    ehr = InMemoryEHR(build_ehr([CASE]))
    outcome, recording = record_document(
        document,
        truth_for(CASE),
        ocr=CachedOCR(TruthOCR(CASE), InMemoryObjectStore()),
        llm=model,
        ehr=ehr,
        second_read=True,
    )
    flag = outcome.segments[0].fields["coverage.member_id"]
    assert (flag.highlight, flag.reason) == (True, "readers_disagree")
    assert outcome.segments[0].fields["referrer.npi"].reason is None
    replayed = replay_document(recording, ehr=ehr)
    assert _without_timing(replayed) == _without_timing(outcome)


def record(tmp_path: Path) -> tuple[DocumentTruth, EvalRecording, Any, InMemoryEHR]:
    document = tmp_path / "doc-t-1.pdf"
    document.write_bytes(pdf_bytes())
    truth = truth_for(CASE)
    ehr = InMemoryEHR(build_ehr([CASE]))
    outcome, recording = record_document(
        document,
        truth,
        ocr=CachedOCR(TruthOCR(CASE), InMemoryObjectStore()),
        llm=OracleLLM(CASE),
        ehr=ehr,
    )
    return truth, recording, outcome, ehr


def _without_timing(outcome: Any) -> dict[str, Any]:
    body: dict[str, Any] = outcome.model_dump(mode="json")
    body.pop("stage_ms")
    return body


def test_record_then_replay_gives_the_same_outcome(tmp_path: Path) -> None:
    truth, recording, recorded, ehr = record(tmp_path)
    assert recorded.error is None, recorded.error
    assert len(recording.calls) == 2  # classify + one extract
    assert recording.pages[0].ocr["words"]

    path = recording_path(tmp_path / "rec", "smoke", truth.document_id)
    recording.save(path)
    replayed = replay_document(EvalRecording.load(path), ehr=ehr)
    assert _without_timing(replayed) == _without_timing(recorded)
    # Replay reports the recorded model latency, not the replay's own speed.
    assert replayed.stage_ms["classify"] >= 1500
    assert replayed.stage_ms["extract"] >= 1500


def test_oracle_run_scores_the_harness_ceiling(tmp_path: Path) -> None:
    truth, _, outcome, _ehr = record(tmp_path)
    metrics = compute_metrics([(truth, outcome)], ehr_patient_ids={KNOWN_ID})
    head = metrics.headline()
    assert head["classification_accuracy"] == 1.0
    assert head["split_accuracy"] == 1.0
    assert head["critical_field_accuracy"] == 1.0
    assert outcome.segments[0].match_decision is MatchDecision.EXISTING
    assert outcome.segments[0].match_fhir_id == KNOWN_ID
    assert head["match_precision"] == 1.0


def test_prompt_change_misses_the_recording(tmp_path: Path) -> None:
    _truth, recording, _, ehr = record(tmp_path)
    recording.calls = {k + "x": v for k, v in recording.calls.items()}  # as if keys changed
    replayed = replay_document(recording, ehr=ehr)
    assert replayed.error == "ReplayMissError"


def test_refax_pages_stop_before_the_model(tmp_path: Path) -> None:
    _, recording, _, ehr = record(tmp_path)
    recording.pages[0].needs_refax = True
    recording.calls = {}
    replayed = replay_document(recording, ehr=ehr)
    assert replayed.error is None
    assert replayed.reasons == ("pages:needs_refax",)


def test_one_weak_page_of_a_fax_does_not_stop_it(tmp_path: Path) -> None:
    _, recording, _, ehr = record(tmp_path)
    prepared = replace(prepare_from_recording(recording, Timer()), needs_refax=frozenset({1}))
    assert not prepared.unreadable
    outcome = run_pipeline(
        "doc", "clean", prepared, llm=ReplayLLM(recording), ehr=ehr, timer=Timer()
    )
    assert len(outcome.segments) == 1
    assert outcome.pages[0].needs_refax
    assert "s1:pages:needs_refax" in outcome.reasons


def test_a_fax_is_unreadable_only_if_every_written_page_is(tmp_path: Path) -> None:
    _, recording, _, _ = record(tmp_path)
    first = recording.pages[0]
    weak = first.model_copy(update={"needs_refax": True})
    blank = first.model_copy(update={"page_no": 2, "blank": True})
    clear = first.model_copy(update={"page_no": 2})
    for pages, unreadable in (
        ([weak], True),
        ([weak, blank], True),
        ([weak, clear], False),
        ([blank], False),
    ):
        recording.pages = pages
        assert prepare_from_recording(recording, Timer()).unreadable is unreadable


def test_cli_replay_report_and_gate(tmp_path: Path) -> None:
    truth, recording, _, _ = record(tmp_path)
    recordings = tmp_path / "recordings"
    recording.save(recording_path(recordings, "smoke", truth.document_id))
    baseline = tmp_path / "baseline.json"
    out = tmp_path / "out"
    common = [
        "run",
        "--split",
        "smoke",
        "--replay",
        "--recordings",
        str(recordings),
        "--out",
        str(out),
        "--baseline",
        str(baseline),
    ]

    assert main([*common, "--update-baseline"]) == 0
    stored = json.loads(baseline.read_text(encoding="utf-8"))
    assert stored["headline"]["critical_field_accuracy"] == 1.0
    assert (out / "index.html").read_text(encoding="utf-8").count("meets") >= 3
    assert len((out / "outcomes.jsonl").read_text(encoding="utf-8").splitlines()) == 1

    assert main(common) == 0  # unchanged code: gate passes

    stored["headline"]["match_recall"] = 1.5  # pretend the baseline was better
    baseline.write_text(json.dumps(stored), encoding="utf-8")
    assert main(common) == 1


def test_held_out_replay_needs_release(tmp_path: Path) -> None:
    from faxfhir_evals.splits import HeldOutAccessError

    with pytest.raises(HeldOutAccessError):
        main(["run", "--split", "held_out", "--replay", "--recordings", str(tmp_path)])


def test_cached_ocr_keeps_the_engine_time(tmp_path: Path) -> None:
    ocr = CachedOCR(TruthOCR(CASE), InMemoryObjectStore())
    _, first = timed_ocr(ocr, 1, b"png")
    _, second = timed_ocr(ocr, 1, b"png")
    assert (ocr.misses, ocr.hits) == (1, 1)
    assert second == pytest.approx(first, abs=0.001)


def test_model_latency_is_counted_once() -> None:
    live, cached = Timer(), Timer()
    with live.stage("extract"):
        time.sleep(0.03)  # the call itself
    measured = live.stage_ms["extract"]
    live.at_least("extract", measured - 5)
    assert live.stage_ms["extract"] == measured
    with cached.stage("extract"):
        pass  # a cached answer returns at once
    cached.at_least("extract", 900)
    assert cached.stage_ms["extract"] == 900


def test_parallel_runs_keep_the_input_order() -> None:
    truths = [truth_for(CASE, f"doc-t-{n}") for n in range(6)]

    def run(n: int) -> DocumentOutcome:
        time.sleep(0.01 * (6 - n))  # later documents finish first
        return DocumentOutcome(document_id=f"doc-t-{n}", tier="clean")

    results = run_all([(t, partial(run, n)) for n, t in enumerate(truths)], workers=3)
    assert [o.document_id for _, o in results] == [t.document_id for t in truths]
