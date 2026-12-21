"""``faxfhir-eval run``: select documents, run the pipeline, score, report, gate.

Replay reads ``evals/recordings/<split>/``; record and live read the dataset
manifest (``data/docs/<seed>/manifest.jsonl``) and the document files. The
held-out split needs ``--release`` in every mode.

Exit codes: 0 success (or gate not armed yet), 1 gate regression, 2 usage error.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from faxfhir_core.classification import PROMPT_ID as CLASSIFY_PROMPT_ID
from faxfhir_core.classification import PROMPT_VERSION as CLASSIFY_PROMPT_VERSION
from faxfhir_core.extraction_draft import PROMPT_ID as EXTRACT_PROMPT_ID
from faxfhir_core.extraction_draft import PROMPT_VERSION as EXTRACT_PROMPT_VERSION
from faxfhir_core.prompts import load_prompt
from faxfhir_core.schemas import SCHEMA_VERSION
from faxfhir_core.second_read import PROMPT_ID as SECOND_READ_ID
from faxfhir_core.second_read import PROMPT_VERSION as SECOND_READ_VERSION
from faxfhir_evals.dataset import (
    MANIFEST_NAME,
    DatasetDriftError,
    SplitMismatchError,
    check_checksums,
    check_splits,
    read_manifest,
    select,
)
from faxfhir_evals.ehr import InMemoryEHR, build_ehr
from faxfhir_evals.gate import compare, read_baseline, write_baseline
from faxfhir_evals.ground_truth import DocumentTruth
from faxfhir_evals.live import (
    BudgetExceededError,
    DirectoryObjectStore,
    MeteredLLM,
    price_env,
    run_label,
)
from faxfhir_evals.metrics import compute_metrics
from faxfhir_evals.outcomes import DocumentOutcome
from faxfhir_evals.recordings import EvalRecording, recording_path
from faxfhir_evals.report import write_report
from faxfhir_evals.runner import Mode, record_document, replay_document, run_all
from faxfhir_evals.splits import Split, assert_split_allowed
from faxfhir_platform.llm import second_read_enabled


def _say(message: str) -> None:
    sys.stdout.write(f"[faxfhir-eval] {message}\n")
    sys.stdout.flush()


@dataclass(frozen=True, slots=True)
class RunOptions:
    split: Split
    mode: Mode
    release: bool
    dataset_dir: Path
    recordings_dir: Path
    out_dir: Path
    baseline_path: Path
    update_baseline: bool
    tolerance: float
    limit: int | None
    env: Mapping[str, str]
    tier: str | None = None
    source: str | None = None
    """Manifest source, live runs only: ``generated`` repeats a run made before real handwriting."""
    profile: str | None = None
    """Image quality, live runs only: one of :class:`~faxfhir_evals.render.specs.Profile`."""
    workers: int = 1
    max_cost_usd: float = 1.0
    cache_dir: Path = Path("data/eval-cache")
    splits_dir: Path = Path("evals/splits")
    allow_drift: bool = False
    """Run on a dataset that is not the committed one; the report then says so."""


def read_env_file(path: Path | None) -> dict[str, str]:
    """``KEY=VALUE`` lines (comments and blanks skipped); values are never printed."""
    values = dict(os.environ)
    if path is None:
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        values.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return values


def run_info(options: RunOptions, documents: int) -> dict[str, Any]:
    return {
        "split": options.split.value,
        "mode": options.mode.value,
        "documents": documents,
        "git_sha": options.env.get("GITHUB_SHA") or options.env.get("FAXFHIR_GIT_SHA") or "local",
        "schema_version": SCHEMA_VERSION,
        "prompts": [f"{prompt}/{version}" for prompt, version in PROMPTS],
        "prompt_sha256": {
            f"{prompt}/{version}": hashlib.sha256(load_prompt(prompt, version).encode()).hexdigest()
            for prompt, version in PROMPTS
        },
    }


PROMPTS = (
    (CLASSIFY_PROMPT_ID, CLASSIFY_PROMPT_VERSION),
    (EXTRACT_PROMPT_ID, EXTRACT_PROMPT_VERSION),
)


def live_run_info(options: RunOptions) -> dict[str, Any]:
    manifest = (options.dataset_dir / MANIFEST_NAME).read_bytes()
    return {
        "label": run_label(options.env),
        "dataset_sha256": hashlib.sha256(manifest).hexdigest(),
        "started_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "workers": options.workers,
        "source": options.source or "all",
        "profile": options.profile or "all",
        "second_read": f"{SECOND_READ_ID}/{SECOND_READ_VERSION}"
        if second_read_enabled(options.env)
        else None,
    }


def dataset_status(options: RunOptions) -> str:
    """``verified``, ``unverified`` (nothing committed for this seed) or ``drifted``."""
    seed = options.dataset_dir.name
    splits = options.splits_dir / f"seed-{seed}.json"
    digests = options.splits_dir / f"seed-{seed}.sha256.json"
    if not splits.is_file():
        return "unverified"
    entries = read_manifest(options.dataset_dir)
    try:
        check_splits(entries, splits)
        if not digests.is_file():
            return "unverified"
        selected = select(entries, options.split, release=options.release)
        check_checksums(options.dataset_dir, selected, digests)
    except (SplitMismatchError, DatasetDriftError):
        if options.allow_drift:
            return "drifted"
        raise
    return "verified"


DocumentRun = Callable[[InMemoryEHR], DocumentOutcome]
"""Runs one document against the run's synthetic EHR (built once all truths are known)."""


def _replay_items(options: RunOptions) -> tuple[list[DocumentTruth], list[DocumentRun]]:
    folder = options.recordings_dir / options.split.value
    paths = sorted(folder.glob("*.json")) if folder.is_dir() else []
    recordings = [EvalRecording.load(p) for p in paths]
    if options.tier:
        recordings = [r for r in recordings if r.tier == options.tier]
    recordings = recordings[: options.limit]
    runs: list[DocumentRun] = [
        partial(lambda rec, ehr: replay_document(rec, ehr=ehr), r) for r in recordings
    ]
    return [r.truth for r in recordings], runs


@dataclass(frozen=True, slots=True)
class _LiveRun:
    document: Path
    truth: DocumentTruth
    profile: str
    options: RunOptions
    ocr: Any
    llm: Any

    def __call__(self, ehr: InMemoryEHR) -> DocumentOutcome:
        outcome, recording = record_document(
            self.document,
            self.truth,
            ocr=self.ocr,
            llm=self.llm,
            ehr=ehr,
            profile=self.profile,
            second_read=second_read_enabled(self.options.env),
        )
        if self.options.mode is Mode.RECORD and outcome.error is None:
            target = recording_path(
                self.options.recordings_dir, self.options.split.value, self.truth.document_id
            )
            recording.save(target)
        return outcome


def _live_items(
    options: RunOptions,
) -> tuple[list[DocumentTruth], list[DocumentRun], MeteredLLM]:
    from faxfhir_platform.llm import build_llm_provider
    from faxfhir_platform.ocr import build_ocr_provider

    entries = select(
        read_manifest(options.dataset_dir),
        options.split,
        release=options.release,
        source=options.source,
        profile=options.profile,
    )
    if options.tier:
        entries = [e for e in entries if e.tier == options.tier]
    entries = entries[: options.limit]
    env = price_env(options.env)
    ocr = build_ocr_provider(env, DirectoryObjectStore(options.cache_dir))
    llm = MeteredLLM(
        build_llm_provider(env, ocr=ocr),
        cache_dir=options.cache_dir / "llm" / run_label(env),
        max_cost_usd=options.max_cost_usd,
    )
    truths: list[DocumentTruth] = []
    runs: list[DocumentRun] = []
    for entry in entries:
        document = options.dataset_dir / entry.file
        truth_file = document.with_name(document.name.split(".")[0] + ".truth.json")
        truth = DocumentTruth.model_validate_json(truth_file.read_text(encoding="utf-8"))
        truths.append(truth)
        runs.append(_LiveRun(document, truth, entry.profile, options, ocr, llm))
    return truths, runs, llm


def run_eval(options: RunOptions) -> int:
    assert_split_allowed(options.split, release=options.release)
    llm: MeteredLLM | None = None
    dataset = ""
    if options.mode is Mode.REPLAY:
        truths, runs = _replay_items(options)
        if not truths:
            _say(
                f"no recordings in {options.recordings_dir / options.split.value}: "
                "gate not armed (record them with --mode record)"
            )
            return 0
    else:
        try:
            dataset = dataset_status(options)
        except (SplitMismatchError, DatasetDriftError) as error:
            _say(str(error))
            return 2
        _say(f"dataset: {dataset}")
        truths, runs, llm = _live_items(options)
        if not truths:
            _say("no ready documents in the dataset for this split")
            return 2

    ehr_data = build_ehr(case for truth in truths for case in truth.cases)
    ehr = InMemoryEHR(ehr_data)
    _say(
        f"{options.mode.value} run on {len(truths)} documents of '{options.split.value}', "
        f"synthetic EHR with {len(ehr_data.known_patient_ids)} known patients"
    )
    results = run_all(
        [(truth, partial(run, ehr)) for truth, run in zip(truths, runs, strict=True)],
        progress=_say,
        workers=options.workers,
    )
    if llm is not None:
        _say(llm.summary())
        if any(outcome.error == BudgetExceededError.__name__ for _, outcome in results):
            _say("budget reached before every document ran: no report written, rerun to resume")
            return 2
    metrics = compute_metrics(results, ehr_patient_ids=ehr_data.known_patient_ids)
    info = run_info(options, len(results))
    if llm is not None:
        info |= live_run_info(options) | {"dataset": dataset}
    index = write_report(options.out_dir, metrics, results, info)
    _say(f"report: {index}")
    headline = metrics.headline()
    for key, value in headline.items():
        _say(f"  {key}: {'n/a' if value is None else round(value, 4)}")

    if options.update_baseline:
        write_baseline(
            options.baseline_path, split=options.split.value, headline=headline, run_info=info
        )
        _say(f"baseline updated: {options.baseline_path}")
        return 0
    baseline = read_baseline(options.baseline_path)
    if baseline is None:
        _say(f"no baseline at {options.baseline_path}: gate not armed (use --update-baseline)")
        return 0
    result = compare(baseline["headline"], headline, tolerance=options.tolerance)
    for line in result.summary_lines():
        _say(f"  {line}")
    if not result.passed:
        _say(f"GATE FAILED: {len(result.regressions)} metric(s) regressed against the baseline")
        return 1
    _say("gate passed")
    return 0
