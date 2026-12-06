"""Time-ordered identifiers.

Every table uses UUIDv7 primary keys (docs/DATA_MODEL.md): they sort by creation
time, which keeps B-tree inserts local and makes ids roughly chronological in logs.
Python 3.12 has no ``uuid.uuid7``, so this module implements RFC 9562 section 5.7.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_counter = 0
_COUNTER_BITS = 12
_COUNTER_MAX = (1 << _COUNTER_BITS) - 1


def uuid7(*, now_ms: int | None = None) -> uuid.UUID:
    """Return a new UUIDv7.

    Layout: 48-bit Unix milliseconds, 4-bit version, 12-bit monotonic counter
    (``rand_a``, RFC 9562 method 1), 2-bit variant, 62 random bits. Ids made by
    one process are strictly increasing even within the same millisecond.
    """
    global _last_ms, _counter
    with _lock:
        ms = time.time_ns() // 1_000_000 if now_ms is None else now_ms
        if ms > _last_ms:
            _last_ms = ms
            _counter = int.from_bytes(os.urandom(2), "big") & 0x3FF  # leave headroom
        else:
            # Same millisecond (or clock moved back): keep the last timestamp, bump counter.
            ms = _last_ms
            _counter += 1
            if _counter > _COUNTER_MAX:
                _last_ms += 1
                ms = _last_ms
                _counter = 0
        counter = _counter

    rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    value = (ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= counter << 64
    value |= 0b10 << 62
    value |= rand_b
    return uuid.UUID(int=value)


def uuid7_timestamp_ms(value: uuid.UUID) -> int:
    """Return the Unix millisecond timestamp embedded in a UUIDv7."""
    if value.version != 7:
        raise ValueError("not a UUIDv7")
    return value.int >> 80
