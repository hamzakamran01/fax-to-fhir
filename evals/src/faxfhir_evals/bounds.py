"""Exact upper limit for an error rate seen in a small sample (Clopper-Pearson, one-sided).

Zero errors in 40 documents does not mean a zero error rate: with 95 percent
confidence it only means a rate below 7.2 percent. Reports print that limit next
to the rate. The unit must be independent observations, so documents are counted,
not fields: the fields of one bad fax tend to fail together.

The limit describes documents like the ones tested. It says nothing about faxes
from a population the test set does not represent.
"""

from __future__ import annotations

import math


def binomial_cdf(errors: int, total: int, rate: float) -> float:
    """P(at most ``errors`` of ``total``) when each is an error with probability ``rate``."""
    if rate <= 0.0:
        return 1.0
    if rate >= 1.0:
        return 1.0 if errors >= total else 0.0
    log_rate, log_rest = math.log(rate), math.log1p(-rate)
    return math.fsum(
        math.exp(
            math.lgamma(total + 1)
            - math.lgamma(k + 1)
            - math.lgamma(total - k + 1)
            + k * log_rate
            + (total - k) * log_rest
        )
        for k in range(errors + 1)
    )


def upper_limit(errors: int, total: int, *, confidence: float = 0.95) -> float:
    """Largest error rate still consistent with the sample; 1.0 when nothing was tested."""
    if not 0 <= errors <= total:
        raise ValueError("errors must be between 0 and total")
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between 0 and 1")
    if errors == total:
        return 1.0
    low, high = errors / total, 1.0
    for _ in range(60):  # bisection; the CDF falls as the rate rises
        middle = (low + high) / 2
        if binomial_cdf(errors, total, middle) > 1.0 - confidence:
            low = middle
        else:
            high = middle
    return high
