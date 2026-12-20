"""Eval report: ``metrics.json``, ``outcomes.jsonl``, ``report.md`` and ``index.html``.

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
    "silent_critical_errors": "Silent critical errors (wrong and not highlighted)",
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


def _table(header: Sequence[str], rows: Sequence[Sequence[object]]) -> list[str]:
    lines = [f"| {' | '.join(header)} |", f"| {' | '.join('---' for _ in header)} |"]
    for row in rows:
        cells = [str(c).replace("|", "\\|").replace("\n", " ") for c in row]
        lines.append(f"| {' | '.join(cells)} |")
    return [*lines, ""]


def render_markdown(metrics: EvalMetrics, run: Mapping[str, Any]) -> str:
    """The same numbers as the HTML report, readable on GitHub."""
    body = metrics.to_json()
    overall = body["overall"]
    lines = [
        f"# Eval report: {run.get('label', run['mode'])} on `{run['split']}`",
        "",
        f"{overall['documents']} synthetic documents, mode `{run['mode']}`, "
        f"git `{run['git_sha']}`, prompts {', '.join(f'`{p}`' for p in run['prompts'])}.",
        "",
        "## Headline",
        "",
    ]
    rows = []
    for key, value in metrics.headline().items():
        target = TARGETS.get(key)
        status = ""
        if target and value is not None:
            status = "meets" if value >= target[1] else "below target"
        goal = f"{target[0]} {_pct(target[1])}" if target else ""
        rows.append([LABELS.get(key, key), _fmt(value, key), goal, status])
    rows += [
        ["Documents needing zero edits", _pct(overall["zero_edit"]["rate"]), "", ""],
        [
            "Field errors highlighted for the reviewer",
            _pct(overall["errors_flagged"]["rate"]),
            "",
            "",
        ],
        [
            "Documents showing a wrong value without a highlight",
            f"{_pct(overall['hidden_error']['rate'])} "
            f"(at most {_pct(overall['hidden_error']['upper_95'])} with 95% confidence)",
            "",
            "",
        ],
        ["ICD-10 codes F1", _pct(overall["icd10"]["f1"]), "", ""],
        ["FHIR R4 valid bundles", _pct(overall["fhir"]["rate"]), "", ""],
        ["Latency p50 / p95", _latency(overall), "", ""],
        ["Cost per referral (USD)", overall["cost_usd"]["per_referral"], "", ""],
    ]
    lines += _table(["Metric", "Value", "Target", "Status"], rows)
    header = ["Group", "Documents", "Critical fields", "All fields", "Zero critical errors"]
    for title, key in (("tier", "by_tier"), ("degradation", "by_profile"), ("layout", "by_layout")):
        lines += [f"## By {title}", ""]
        lines += _table(
            header,
            [
                [
                    f"`{name}`",
                    g["documents"],
                    _pct(g["critical_fields"]["rate"]),
                    _pct(g["all_fields"]["rate"]),
                    _pct(g["zero_critical_error"]["rate"]),
                ]
                for name, g in body[key].items()
            ],
        )
    lines += ["## Fields", ""]
    lines += _table(
        ["Field", "Exact", "Normalized", "Fuzzy", "Wrong", "Missing", "Hallucinated"],
        [
            [
                f"`{path}`",
                _pct(f["exact"]["rate"]),
                _pct(f["normalized"]["rate"]),
                _pct(f["fuzzy"]["rate"]) if f["fuzzy"] else "",
                f["wrong"],
                f["missed"],
                f["hallucinated"],
            ]
            for path, f in overall["fields"].items()
        ],
    )
    lines += ["## Calibration", ""]
    lines += _table(
        ["Confidence", "Fields", "Correct"],
        [
            [f"{r['low']} to {r['high']}", r["total"], _pct(r["rate"])]
            for r in overall["calibration"]
        ],
    )
    lines += ["## Worst failures (unflagged first, then critical)", ""]
    lines += _table(
        ["Document", "Field", "Outcome", "Expected", "Got", "Flagged"],
        [
            [
                f["document_id"],
                f"`{f['field']}`",
                f["outcome"],
                f["expected"] or "",
                f["got"] or "",
                "yes" if f["flagged"] else "no",
            ]
            for f in body["worst_failures"]
        ],
    )
    return "\n".join(lines).rstrip() + "\n"


def _latency(overall: Mapping[str, Any]) -> str:
    return f"{_ms(overall['latency_ms']['p50'])} / {_ms(overall['latency_ms']['p95'])}"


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
    (out_dir / "report.md").write_text(render_markdown(metrics, run), encoding="utf-8")
    index = out_dir / "index.html"
    index.write_text(render_html(metrics, run), encoding="utf-8")
    return index
