"""The exact binomial limit, checked against closed forms and the defining property."""

from __future__ import annotations

import pytest

from faxfhir_evals.bounds import binomial_cdf, upper_limit


@pytest.mark.parametrize("total", [1, 40, 110, 2995])
def test_zero_errors_matches_the_closed_form(total: int) -> None:
    assert upper_limit(0, total) == pytest.approx(1 - 0.05 ** (1 / total), abs=1e-9)


def test_limit_is_where_the_observation_becomes_unlikely() -> None:
    limit = upper_limit(4, 40)
    assert 0.1 < limit < 0.25
    assert binomial_cdf(4, 40, limit) == pytest.approx(0.05, abs=1e-6)


def test_more_evidence_tightens_and_more_errors_loosen() -> None:
    assert upper_limit(2, 200) < upper_limit(1, 100) < upper_limit(2, 100)


def test_edges() -> None:
    assert upper_limit(0, 0) == upper_limit(3, 3) == 1.0
    with pytest.raises(ValueError, match="between 0 and total"):
        upper_limit(5, 4)
    with pytest.raises(ValueError, match="confidence"):
        upper_limit(0, 4, confidence=1.0)
