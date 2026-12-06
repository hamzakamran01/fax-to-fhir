"""Dataset tiers and splits (docs/EVALS.md).

The held-out split is never used while tuning prompts, thresholds or weights.
The runner only reads it for a release run, which must be requested explicitly.
"""

from __future__ import annotations

from enum import StrEnum


class Tier(StrEnum):
    CLEAN = "clean"
    DEGRADED = "degraded"
    HANDWRITTEN = "handwritten"
    REAL_WORLD_CAPTURE = "real_world_capture"
    PACKETS_EDGE_CASES = "packets_edge_cases"


class Split(StrEnum):
    DEV = "dev"
    SMOKE = "smoke"
    """40-document subset of DEV used by the CI gate."""
    HELD_OUT = "held_out"


TIER_TARGET_COUNTS: dict[Tier, int] = {
    Tier.CLEAN: 80,
    Tier.DEGRADED: 120,
    Tier.HANDWRITTEN: 60,
    Tier.REAL_WORLD_CAPTURE: 40,
    Tier.PACKETS_EDGE_CASES: 40,
}

SPLIT_TARGET_COUNTS: dict[Split, int] = {Split.DEV: 200, Split.SMOKE: 40, Split.HELD_OUT: 140}


class HeldOutAccessError(RuntimeError):
    """Raised when code tries to read the held-out split outside a release run."""


def assert_split_allowed(split: Split, *, release: bool) -> None:
    """Guard used by every dataset loader."""
    if split is Split.HELD_OUT and not release:
        raise HeldOutAccessError("held-out split is only readable in a release run (--release)")
