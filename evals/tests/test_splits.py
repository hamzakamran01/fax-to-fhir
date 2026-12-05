import pytest

from faxfhir_evals.cli import main
from faxfhir_evals.splits import (
    SPLIT_TARGET_COUNTS,
    TIER_TARGET_COUNTS,
    HeldOutAccessError,
    Split,
    assert_split_allowed,
)


def test_targets_match_the_prd() -> None:
    assert sum(TIER_TARGET_COUNTS.values()) == 340
    assert SPLIT_TARGET_COUNTS[Split.DEV] + SPLIT_TARGET_COUNTS[Split.HELD_OUT] == 340


def test_held_out_is_blocked_without_release() -> None:
    with pytest.raises(HeldOutAccessError):
        assert_split_allowed(Split.HELD_OUT, release=False)
    assert_split_allowed(Split.HELD_OUT, release=True)
    assert_split_allowed(Split.DEV, release=False)


def test_cli_refuses_held_out_without_release() -> None:
    with pytest.raises(HeldOutAccessError):
        main(["run", "--split", "held_out"])


def test_cli_smoke_placeholder_exits_zero() -> None:
    assert main(["run", "--split", "smoke", "--replay"]) == 0
