"""Slow down callers whose webhook requests keep being rejected (threat model R6).

Only rejected requests count. A fax provider with a valid signature is never slowed down,
however busy it is: a dropped fax is worse than a busy minute. An address that used up its
failures gets 429 before its next body is read.

State is kept per API process. Behind a reverse proxy, uvicorn must trust that proxy
(``FORWARDED_ALLOW_IPS``), otherwise every caller has the address of the proxy and one
attacker can lock out the real provider.
"""

from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Callable

from fastapi import HTTPException, Request

MAX_TRACKED = 10_000
"""Addresses remembered at once. The one seen longest ago is forgotten first."""


def client_key(host: str | None) -> str:
    """One IPv4 address, or a whole IPv6 /64, because one customer usually owns that."""
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


class FailureLimiter:
    """Allows ``per_minute`` failures at once and gives them back evenly over a minute."""

    def __init__(self, per_minute: int, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._lock = threading.Lock()
        self._used: OrderedDict[str, tuple[float, float]] = OrderedDict()
        """Failures not given back yet, and when that was computed."""

    def _current(self, key: str, now: float) -> float:
        used, at = self._used.get(key, (0.0, now))
        return max(0.0, used - (now - at) * self.per_minute / 60)

    def retry_after(self, key: str) -> int | None:
        """Seconds to wait, or None if the caller may go on."""
        if self.per_minute <= 0:
            return None
        with self._lock:
            over = self._current(key, self._clock()) - (self.per_minute - 1)
        return math.ceil(over * 60 / self.per_minute) if over > 0 else None

    def failed(self, key: str) -> None:
        if self.per_minute <= 0:
            return
        with self._lock:
            now = self._clock()
            self._used[key] = (self._current(key, now) + 1, now)
            self._used.move_to_end(key)
            while len(self._used) > MAX_TRACKED:
                self._used.popitem(last=False)


def _limiter(request: Request) -> tuple[FailureLimiter, str]:
    limiter: FailureLimiter = request.app.state.webhook_failures
    return limiter, client_key(request.client.host if request.client else None)


async def refuse_repeat_failures(request: Request) -> None:
    """Dependency of the webhook routes. Runs before the body is read."""
    limiter, key = _limiter(request)
    wait = limiter.retry_after(key)
    if wait is not None:
        raise HTTPException(
            status_code=429,
            detail={"reason": "too_many_failures"},
            headers={"Retry-After": str(wait)},
        )


def count_failure(request: Request) -> None:
    limiter, key = _limiter(request)
    limiter.failed(key)
