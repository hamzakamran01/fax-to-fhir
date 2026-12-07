"""The CI eval gate: compare a run's headline metrics with the accepted baseline.

Replay is deterministic, so the default tolerance is zero: any drop in a
"higher is better" metric, or any rise in a "lower is better" count, means a
code change altered pipeline behavior and fails the gate. Improvements pass and
are reported, so the baseline can be refreshed deliberately
(``faxfhir-eval run ... --update-baseline``) with the delta recorded in
docs/DECISIONS.md.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BASELINE_FORMAT = "1"
LOWER_IS_BETTER = frozenset({"silent_critical_errors", "failed_documents"})


@dataclass(frozen=True, slots=True)
class Delta:
    metric: str
    baseline: float | None
    current: float | None

    @property
    def change(self) -> float | None:
        if self.baseline is None or self.current is None:
            return None
        return self.current - self.baseline

    def regressed(self, tolerance: float) -> bool:
        if self.baseline is None:
            return False  # a new metric cannot regress
        if self.current is None:
            return True  # a metric the baseline had is gone
        change = self.current - self.baseline
        if self.metric in LOWER_IS_BETTER:
            return change > tolerance
        return change < -tolerance


@dataclass(frozen=True, slots=True)
class GateResult:
    deltas: tuple[Delta, ...]
    tolerance: float

    @property
    def regressions(self) -> tuple[Delta, ...]:
        return tuple(d for d in self.deltas if d.regressed(self.tolerance))

    @property
    def passed(self) -> bool:
        return not self.regressions

    def summary_lines(self) -> list[str]:
        lines = []
        for d in self.deltas:
            mark = "REGRESSED" if d.regressed(self.tolerance) else "ok"
            change = "" if d.change is None else f" ({d.change:+.4f})"
            lines.append(f"{mark:9} {d.metric}: {d.baseline} -> {d.current}{change}")
        return lines


def compare(
    baseline: Mapping[str, float | None],
    current: Mapping[str, float | None],
    *,
    tolerance: float = 0.0,
) -> GateResult:
    names = sorted(set(baseline) | set(current))
    return GateResult(
        deltas=tuple(Delta(n, baseline.get(n), current.get(n)) for n in names),
        tolerance=tolerance,
    )


def read_baseline(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != BASELINE_FORMAT:
        raise ValueError(f"unsupported baseline format in {path}")
    return data


def write_baseline(
    path: Path, *, split: str, headline: Mapping[str, float | None], run_info: Mapping[str, Any]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "format": BASELINE_FORMAT,
        "split": split,
        "headline": dict(headline),
        "run": dict(run_info),
    }
    path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
