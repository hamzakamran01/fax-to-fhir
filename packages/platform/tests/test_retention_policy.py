"""Retention settings: off unless asked for, and mistakes stop the worker at start."""

from __future__ import annotations

import pytest

from faxfhir_platform.retention import RetentionPolicy, policy_from_env

DAYS, ORIGINAL = "FAXFHIR_RETENTION_DAYS", "FAXFHIR_RETENTION_ORIGINAL_DAYS"


def test_nothing_is_deleted_unless_it_is_set() -> None:
    assert policy_from_env({}) is None
    assert policy_from_env({DAYS: " "}) is None


def test_days_are_read() -> None:
    assert policy_from_env({DAYS: "30"}) == RetentionPolicy(30, None)
    assert policy_from_env({DAYS: "30", ORIGINAL: "2555"}) == RetentionPolicy(30, 2555)


@pytest.mark.parametrize(
    "env",
    [
        {DAYS: "0"},
        {DAYS: "-1"},
        {DAYS: "thirty"},
        {ORIGINAL: "30"},  # the original alone makes no sense
        {DAYS: "30", ORIGINAL: "7"},
    ],
)
def test_a_mistake_is_an_error(env: dict[str, str]) -> None:
    with pytest.raises(ValueError, match=r"."):
        policy_from_env(env)
