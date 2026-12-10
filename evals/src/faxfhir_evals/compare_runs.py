"""``faxfhir-eval compare A B``: what changed between two reports.

Reads two ``metrics.json`` files (or the report folders holding them) and prints
the headline deltas, then every field whose accuracy or error counts moved.
Comparing runs over different documents is allowed but said out loud.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def load_metrics(path: Path) -> dict[str, Any]:
    file = path / "metrics.json" if path.is_dir() else path
    body: dict[str, Any] = json.loads(file.read_text(encoding="utf-8"))
    return body


def _delta(before: float | None, after: float | None) -> str:
    if before is None or after is None:
        return f"{before} -> {after}"
    return f"{before:.4f} -> {after:.4f} ({after - before:+.4f})"


def compare_lines(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    run_a, run_b = a.get("run", {}), b.get("run", {})
    for key in ("split", "documents", "dataset_sha256"):
        if run_a.get(key) != run_b.get(key):
            lines.append(f"warning: runs differ in {key}: {run_a.get(key)} vs {run_b.get(key)}")
    lines.append(f"A: {run_a.get('label', '?')}   B: {run_b.get('label', '?')}")
    lines.append("headline")
    for key in sorted(set(a["headline"]) | set(b["headline"])):
        lines.append(f"  {key}: {_delta(a['headline'].get(key), b['headline'].get(key))}")
    lines.append("fields that moved (normalized accuracy; wrong/missing/hallucinated)")
    fields_a, fields_b = a["overall"]["fields"], b["overall"]["fields"]
    for path in sorted(set(fields_a) & set(fields_b)):
        fa, fb = fields_a[path], fields_b[path]
        counts_a, counts_b = _counts(fa), _counts(fb)
        rate_a, rate_b = fa["normalized"]["rate"], fb["normalized"]["rate"]
        if rate_a != rate_b or counts_a != counts_b:
            lines.append(f"  {path}: {_delta(rate_a, rate_b)}  {counts_a} -> {counts_b}")
    return lines


def _counts(field: Mapping[str, Any]) -> str:
    return "/".join(str(field.get(k, "?")) for k in ("wrong", "missed", "hallucinated"))
