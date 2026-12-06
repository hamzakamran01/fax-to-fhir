"""Redacting JSON logs, including the canary PHI test (docs/SECURITY.md).

Canary values are pushed through every channel a value could leak by: message
arguments, f-string-free extras, nested extras, exception messages, chained
exceptions, stack info and third-party loggers. None may reach the output.
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator

import pytest

from faxfhir_platform.logs import configure_logging

CANARY = "CANARY-PHI-7f3a"


@pytest.fixture
def captured() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    configure_logging(service="test", level="DEBUG", stream=stream, quiet_libraries=())
    yield stream
    for handler in list(root.handlers):
        root.removeHandler(handler)
    for handler in saved_handlers:
        root.addHandler(handler)
    root.setLevel(saved_level)


def lines(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_output_is_json_with_allowed_extras(captured: io.StringIO) -> None:
    logging.getLogger("faxfhir.test").info(
        "job claimed", extra={"job_id": "j-1", "attempt": 2, "duration_ms": 1.5}
    )
    (entry,) = lines(captured)
    assert entry["msg"] == "job claimed"
    assert (entry["job_id"], entry["attempt"], entry["duration_ms"]) == ("j-1", 2, 1.5)
    assert (entry["service"], entry["level"], entry["logger"]) == ("test", "INFO", "faxfhir.test")


def test_unknown_and_non_scalar_extras_are_dropped(captured: io.StringIO) -> None:
    logging.getLogger("faxfhir.test").info(
        "extracted", extra={"patient_name": "x", "count": [1, 2], "page_no": 1}
    )
    (entry,) = lines(captured)
    assert "patient_name" not in entry
    assert "count" not in entry
    assert entry["page_no"] == 1
    assert entry["dropped_keys"] == ["count", "patient_name"]


def test_canary_never_reaches_output(captured: io.StringIO) -> None:
    log = logging.getLogger("faxfhir.pipeline")
    log.debug("value is %s", CANARY)
    log.info("extracted", extra={"given_name": CANARY, "fields": {"name": CANARY}})
    log.info("weird", extra={"stage": {"nested": CANARY}})
    try:
        try:
            raise ValueError(f"bad NPI {CANARY}")
        except ValueError as inner:
            raise RuntimeError(f"wrapped {CANARY}") from inner
    except RuntimeError:
        log.exception("stage failed", extra={"error_class": "RuntimeError"})
    log.warning("with stack", stack_info=True)
    logging.getLogger("botocore.endpoint").debug("Making request: body=%s", CANARY)
    logging.getLogger("somelib.client").info("params %s", (CANARY,))
    logging.getLogger("uvicorn.error").error(f"failed for {CANARY}")  # noqa: G004

    output = captured.getvalue()
    assert output.count("\n") == 8
    assert CANARY not in output


def test_args_are_flagged_not_interpolated(captured: io.StringIO) -> None:
    logging.getLogger("faxfhir.test").info("count %d", 5)
    (entry,) = lines(captured)
    assert entry["msg"] == "count %d"
    assert entry["args_dropped"] is True


def test_exceptions_log_class_and_frames_only(captured: io.StringIO) -> None:
    try:
        raise KeyError("secret")
    except KeyError:
        logging.getLogger("faxfhir.test").exception("lookup failed")
    (entry,) = lines(captured)
    assert entry["error_class"] == "KeyError"
    frames = entry["frames"]
    assert isinstance(frames, list)
    assert any("test_exceptions_log_class_and_frames_only" in f for f in frames)


def test_third_party_messages_are_suppressed_except_safe_list(captured: io.StringIO) -> None:
    logging.getLogger("httpx").warning("HTTP Request: POST /x")
    logging.getLogger("alembic.runtime.migration").info("Running upgrade  -> 0001")
    first, second = lines(captured)
    assert first["msg"] == "third-party message suppressed"
    assert second["msg"] == "Running upgrade  -> 0001"


def test_noisy_libraries_are_raised_to_warning() -> None:
    stream = io.StringIO()
    root = logging.getLogger()
    saved = list(root.handlers), root.level
    try:
        configure_logging(service="t", level="DEBUG", stream=stream)
        assert logging.getLogger("botocore").level == logging.WARNING
        assert logging.getLogger("sqlalchemy").level == logging.WARNING
    finally:
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in saved[0]:
            root.addHandler(handler)
        root.setLevel(saved[1])
        logging.getLogger("botocore").setLevel(logging.NOTSET)
        logging.getLogger("sqlalchemy").setLevel(logging.NOTSET)
