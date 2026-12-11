"""Structured JSON logging with allow-list redaction (docs/SECURITY.md section 1).

The rule is "log ids, states, counts, durations; never values". This formatter
enforces it mechanically instead of trusting every call site:

* **Message text must be a constant.** ``%``-style arguments are dropped (they
  are where values sneak in: ``log.info("got %s", name)``), and the record
  carries ``"args_dropped": true`` so the mistake is visible in review.
* **Extras are allow-listed.** Only keys in :data:`ALLOWED_EXTRA_KEYS` are
  emitted. Other keys are dropped and their names (code identifiers, never
  values) are listed under ``"dropped_keys"``.
* **Exceptions log type and location only.** Exception messages and traceback
  source lines can embed values, so only the class name and the
  ``file:line:function`` frames are written.
* **Third-party loggers are muted to metadata.** Libraries (botocore, httpx,
  sqlalchemy, uvicorn) may log request bodies or SQL parameters at DEBUG, so
  their message text is replaced unless the logger is in a short safe list.

Allowed extra values must be scalars (str, int, float, bool, None); anything
else is dropped as well.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sys
from collections.abc import Iterable
from typing import Any

ALLOWED_EXTRA_KEYS: frozenset[str] = frozenset(
    {
        # identifiers
        "document_id",
        "job_id",
        "page_no",
        "segment_no",
        "run_id",
        "task_id",
        "request_id",
        "trace_id",
        "idempotency_key",
        "worker_id",
        # pipeline facts
        "stage",
        "stage_version",
        "tool",
        "state",
        "from_state",
        "to_state",
        "attempt",
        "outcome",
        "source",
        "reason_code",
        "duplicate",
        "content_type",
        "resource_type",
        "decision",
        "truncated",
        "write_state",
        "fhir_server",
        # measurements
        "count",
        "created_count",
        "existing_count",
        "page_count",
        "size_bytes",
        "duration_ms",
        "status_code",
        "cost_usd",
        "input_tokens",
        "output_tokens",
        # errors
        "error_class",
        # process
        "service",
        "env",
        "health_port",
        "port",
        "method",
        "route",
    }
)

SAFE_THIRD_PARTY_LOGGERS: frozenset[str] = frozenset({"alembic.runtime.migration"})
"""Library loggers whose messages are known to be static (no data values)."""

FIRST_PARTY_PREFIX = "faxfhir"

# Attributes every LogRecord has; anything else on a record came from ``extra=``.
_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


def _is_scalar(value: object) -> bool:
    return value is None or isinstance(value, str | int | float | bool)


class RedactingJsonFormatter(logging.Formatter):
    """Formats records as one JSON object per line, applying the rules above."""

    def __init__(self, *, service: str, env: str = "local") -> None:
        super().__init__()
        self._static = {"service": service, "env": env}

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": dt.datetime.fromtimestamp(record.created, dt.UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            **self._static,
        }
        first_party = record.name == FIRST_PARTY_PREFIX or record.name.startswith(
            FIRST_PARTY_PREFIX + "."
        )
        if first_party or record.name in SAFE_THIRD_PARTY_LOGGERS:
            # record.msg, not getMessage(): never interpolate arguments.
            out["msg"] = str(record.msg)
            if record.args:
                out["args_dropped"] = True
        else:
            out["msg"] = "third-party message suppressed"

        dropped: list[str] = []
        for key, value in vars(record).items():
            if key in _STANDARD_ATTRS:
                continue
            if key in ALLOWED_EXTRA_KEYS and _is_scalar(value):
                out[key] = value
            else:
                dropped.append(key)
        if dropped:
            out["dropped_keys"] = sorted(dropped)

        if record.exc_info and record.exc_info[0] is not None:
            exc_type, _exc, tb = record.exc_info
            out["error_class"] = exc_type.__name__
            out["frames"] = _frames(tb)
        if record.stack_info:
            out["stack_dropped"] = True
        return json.dumps(out, ensure_ascii=False, default=lambda _: "<unserializable>")


def _frames(tb: Any, limit: int = 20) -> list[str]:
    frames: list[str] = []
    while tb is not None and len(frames) < limit:
        code = tb.tb_frame.f_code
        frames.append(f"{code.co_filename.rsplit('/', 1)[-1]}:{tb.tb_lineno}:{code.co_name}")
        tb = tb.tb_next
    return frames


NOISY_LIBRARIES: tuple[str, ...] = (
    "botocore",
    "boto3",
    "urllib3",
    "s3transfer",
    "httpx",
    "httpcore",
    "sqlalchemy",
    "uvicorn.access",
    "multipart",
)


def configure_logging(
    *,
    service: str,
    level: str = "INFO",
    env: str = "local",
    stream: Any = None,
    quiet_libraries: Iterable[str] = NOISY_LIBRARIES,
) -> logging.Handler:
    """Install the redacting JSON handler on the root logger and return it.

    Replaces existing root handlers so nothing writes unformatted lines.
    """
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(RedactingJsonFormatter(service=service, env=env))
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(level.upper())
    for name in quiet_libraries:
        logging.getLogger(name).setLevel(logging.WARNING)
    # Uvicorn installs its own handlers; route its loggers through ours instead.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lib = logging.getLogger(name)
        lib.handlers.clear()
        lib.propagate = True
    return handler
