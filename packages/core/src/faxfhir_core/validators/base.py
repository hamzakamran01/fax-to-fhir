"""Common result type for validators.

A validator never raises on bad data and never rejects an extraction: it
returns a status per field, which the router (F6) turns into review flags. The
``code`` is a fixed machine-readable reason, safe to log and to show in the UI;
it never contains the value itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Status(StrEnum):
    OK = "ok"
    WARNING = "warning"
    """Plausible but unusual (for example ZIP prefix does not match the state)."""
    INVALID = "invalid"
    """Cannot be right (bad check digit, future birth date)."""
    MISSING = "missing"
    NOT_CHECKED = "not_checked"
    """The check needs data that is not available (for example no code set loaded)."""


@dataclass(frozen=True, slots=True)
class Check:
    status: Status
    code: str
    normalized: str | None = None
    """Canonical form when the input was valid (E.164 phone, uppercase ICD code).
    It is PHI like the input: store it, never log it."""

    @property
    def passed(self) -> bool:
        return self.status in (Status.OK, Status.WARNING)


def ok(code: str = "ok", normalized: str | None = None) -> Check:
    return Check(Status.OK, code, normalized)


def missing() -> Check:
    return Check(Status.MISSING, "missing")
