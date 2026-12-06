"""Retry policy for pipeline jobs and outbox writes (docs/adr/0002).

Exponential backoff with full jitter: the delay for attempt ``n`` is a random
value in ``[0, min(cap, base * 2 ** (n - 1))]``. Jitter spreads retries so a
provider outage does not end in a thundering herd when it recovers.
"""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 5
    """Total tries including the first. After this many failures the job is dead-lettered."""
    base_seconds: float = 2.0
    cap_seconds: float = 300.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_seconds <= 0 or self.cap_seconds < self.base_seconds:
            raise ValueError("need 0 < base_seconds <= cap_seconds")

    def ceiling(self, attempt: int) -> float:
        """Upper bound of the delay after failed attempt ``attempt`` (1-based)."""
        if attempt < 1:
            raise ValueError("attempt is 1-based")
        # Cap the exponent too, so a large attempt number cannot overflow a float.
        exponent = min(attempt - 1, 32)
        return float(min(self.cap_seconds, self.base_seconds * 2**exponent))

    def delay(self, attempt: int, rng: random.Random | None = None) -> float:
        """Seconds to wait before retrying after failed attempt ``attempt``."""
        source = rng if rng is not None else _rng
        return source.uniform(0.0, self.ceiling(attempt))

    def exhausted(self, attempts: int) -> bool:
        """True when ``attempts`` tries have been used and no retry is left."""
        return attempts >= self.max_attempts


_rng = random.Random()  # noqa: S311  (jitter, not security)
