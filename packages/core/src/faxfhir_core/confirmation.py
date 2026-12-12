"""Patient confirmation by SMS (PRD F19): message template, replies, send outcomes.

Pure rules; the outbox, the relay and the provider adapters live in the
platform and worker packages (ADR 0022).

* **Minimum necessary.** SMS is not a secure channel and a number on a fax can
  be wrong, so the message names the clinic and a callback number only: no
  patient name, no diagnosis, no specialty.
* **Replies.** ``YES`` confirms the number, ``NO`` or ``WRONG`` says it is the
  wrong person, the carrier stop words opt the number out; anything else is
  kept as ``other`` for staff to read in the provider console.
* **At most once.** An SMS cannot be recalled and providers offer no
  idempotency key, so a send whose outcome is unknown is never retried by the
  system. :class:`SendOutcome` says which failures are safe to retry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from faxfhir_core.validators.fields import check_us_phone

TEMPLATE_VERSION = "1"
"""Bump on any change to :func:`confirmation_message`."""
MAX_SMS_LENGTH = 320
"""Two SMS segments; the template stays well under it."""


@dataclass(frozen=True, slots=True)
class ClinicIdentity:
    name: str
    phone: str


def confirmation_message(clinic: ClinicIdentity) -> str:
    """The confirmation text. Contains no patient data."""
    message = (
        f"{clinic.name}: we received a referral and would like to schedule a visit. "
        f"Reply YES if this is the right number to reach you, or call {clinic.phone}. "
        "Reply STOP to opt out."
    )
    if len(message) > MAX_SMS_LENGTH:
        raise ValueError("message_too_long")
    return message


def sms_number(raw: str | None) -> str | None:
    """A US number in E.164 when it is a valid NANP number, else None."""
    check = check_us_phone(raw)
    return check.normalized if check.passed else None


class Reply(StrEnum):
    CONFIRMED = "confirmed"
    WRONG_NUMBER = "wrong_number"
    OPTED_OUT = "opted_out"
    OTHER = "other"


_STOP_WORDS = frozenset(
    {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT", "REVOKE", "OPTOUT"}
)
_YES_WORDS = frozenset({"YES", "Y", "CONFIRM", "CONFIRMED", "OK", "OKAY", "SI"})
_NO_WORDS = frozenset({"NO", "N", "WRONG", "WRONGNUMBER"})
_WORD = re.compile(r"[A-Za-z]+")


def parse_reply(body: str) -> Reply:
    """Classify a reply by its first word (carrier keywords are single words)."""
    words = _WORD.findall(body.upper())
    if not words:
        return Reply.OTHER
    joined = "".join(words[:2])
    first = words[0]
    if first in _STOP_WORDS or joined in _STOP_WORDS:
        return Reply.OPTED_OUT
    if first in _NO_WORDS or joined in _NO_WORDS:
        return Reply.WRONG_NUMBER
    if first in _YES_WORDS:
        return Reply.CONFIRMED
    return Reply.OTHER


class SendOutcome(StrEnum):
    """What a provider failure means for the message."""

    NOT_SENT = "not_sent"
    """The provider never got the request (connection refused, DNS): safe to retry."""
    REJECTED = "rejected"
    """The provider refused it (invalid number, opted out, bad credentials): do not retry."""
    UNKNOWN = "unknown"
    """It may have been sent (timeout, 5xx, crash): a person checks; never resent automatically."""
