"""Eval report: ``metrics.json``, ``outcomes.jsonl`` and a self-contained ``index.html``.

The HTML shows the headline numbers next to the PRD targets, then the same
metrics per tier, per field, calibration and latency per stage. Numbers are
shown as published: below-target values are marked, never hidden.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from faxfhir_evals.ground_truth import DocumentTruth
from faxfhir_evals.metrics import EvalMetrics
from faxfhir_evals.outcomes import DocumentOutcome

TARGETS: dict[str, tuple[str, float]] = {
    # metric: (comparison, target) from PRD section 7 / docs/EVALS.md
    "critical_field_accuracy": (">=", 0.95),
    "zero_critical_error_rate": (">=", 0.85),
    "classification_accuracy": (">=", 0.97),
    "match_precision": (">=", 0.98),
}

LABELS: dict[str, str] = {
    "critical_field_accuracy": "Critical fields correct after validation",
    "field_accuracy": "All fields correct after validation",
    "zero_critical_error_rate": "Documents with zero critical errors",
    "classification_accuracy": "Page classification accuracy",
    "split_accuracy": "Packet split accuracy",
    "match_precision": "Patient match precision",
    "match_recall": "Patient match recall",
    "silent_critical_errors": "Silent critical errors (wrong, unflagged, sent to review)",
    "failed_documents": "Documents the pipeline failed on",
}


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _fmt(value: float | None, key: str) -> str:
    if value is None:
        return "n/a"
    if key in ("silent_critical_errors", "failed_documents"):
        return str(int(value))
    return _pct(value)


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value / 1000:.2f} s"


def render_html(metrics: EvalMetrics, run: Mapping[str, Any]) -> str:
    from faxfhir_core.schemas import CRITICAL_FIELD_PATHS

    env = Environment(
        loader=PackageLoader("faxfhir_evals", "templates"),
        autoescape=select_autoescape(default=True, default_for_string=True),
    )
    body = metrics.to_json()
    return env.get_template("report.html.j2").render(
        run=run,
        metrics=body,
        headline=metrics.headline(),
        overall=body["overall"],
        tiers=body["by_tier"],
        stages=body["stage_latency_ms"],
        labels=LABELS,
        targets=TARGETS,
        critical=CRITICAL_FIELD_PATHS,
        pct=_pct,
        fmt=_fmt,
        ms=_ms,
    )


def write_report(
    out_dir: Path,
    metrics: EvalMetrics,
    results: Sequence[tuple[DocumentTruth, DocumentOutcome]],
    run: Mapping[str, Any],
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(
        json.dumps({"run": dict(run), **metrics.to_json()}, indent=1, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with (out_dir / "outcomes.jsonl").open("w", encoding="utf-8") as handle:
        for _, outcome in results:
            handle.write(outcome.model_dump_json() + "\n")
    index = out_dir / "index.html"
    index.write_text(render_html(metrics, run), encoding="utf-8")
    return index
