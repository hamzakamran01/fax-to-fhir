"""Twilio Programmable Messaging adapter (PRD F19, ADR 0022).

Built and tested against recorded HTTP exchanges; it has not been run against
Twilio from this repository (no account). Outcome mapping, so the relay can stay
at most once:

* connection errors before a byte is sent (DNS, refused): ``not_sent`` (retry);
* 4xx answers (invalid number, unsubscribed recipient, bad credentials):
  ``rejected`` (never retried);
* timeouts, other transport errors, 429 and 5xx: ``unknown``; Twilio may have
  queued the message, so a person checks the console instead of a resend.

Inbound webhooks are authenticated with :func:`verify_twilio_signature`
(HMAC-SHA1 of the full URL plus the sorted form parameters, base64).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field

import httpx

from faxfhir_core.confirmation import SendOutcome
from faxfhir_core.providers import SMSError

API_BASE = "https://api.twilio.com/2010-04-01/"

log = logging.getLogger("faxfhir.sms.twilio")


@dataclass(frozen=True, slots=True)
class TwilioSettings:
    account_sid: str
    auth_token: str = field(repr=False)
    from_number: str
    """E.164 sender, or a Messaging Service SID starting with ``MG``."""
    timeout_seconds: float = 10.0
    status_callback_url: str = ""


class TwilioSMS:
    name = "twilio"

    def __init__(
        self,
        settings: TwilioSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = API_BASE,
    ) -> None:
        self._settings = settings
        self._http = httpx.Client(
            base_url=base_url,
            timeout=settings.timeout_seconds,
            transport=transport,
            auth=(settings.account_sid, settings.auth_token),
        )

    def send(self, *, to_e164: str, body: str, client_reference: str) -> str:
        form = {"To": to_e164, "Body": body}
        sender = self._settings.from_number
        form["MessagingServiceSid" if sender.startswith("MG") else "From"] = sender
        if self._settings.status_callback_url:
            form["StatusCallback"] = self._settings.status_callback_url
        path = f"Accounts/{self._settings.account_sid}/Messages.json"
        try:
            response = self._http.post(path, data=form)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise SMSError(SendOutcome.NOT_SENT.value, type(exc).__name__) from None
        except httpx.HTTPError as exc:
            raise SMSError(SendOutcome.UNKNOWN.value, type(exc).__name__) from None
        status = response.status_code
        log.info("twilio send", extra={"status_code": status, "client_reference": client_reference})
        if status in (200, 201):
            sid = str(response.json().get("sid", ""))
            if not sid:
                raise SMSError(SendOutcome.UNKNOWN.value, "MissingMessageSid")
            return sid
        if status == 429 or status >= 500:
            raise SMSError(SendOutcome.UNKNOWN.value, f"HTTPStatus{status}")
        code = (
            response.json().get("code")
            if "json" in response.headers.get("content-type", "")
            else None
        )
        raise SMSError(
            SendOutcome.REJECTED.value, f"Twilio{code}" if code else f"HTTPStatus{status}"
        )

    def close(self) -> None:
        self._http.close()


def twilio_signature(auth_token: str, url: str, params: Mapping[str, str]) -> str:
    """The ``X-Twilio-Signature`` Twilio computes for a form POST to ``url``."""
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def verify_twilio_signature(
    auth_token: str, url: str, params: Mapping[str, str], signature: str
) -> bool:
    """Constant-time check of an inbound webhook's signature."""
    if not auth_token or not signature:
        return False
    return hmac.compare_digest(twilio_signature(auth_token, url, params), signature)
