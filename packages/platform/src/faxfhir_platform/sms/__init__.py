"""SMS providers for patient confirmation (PRD F19, ADR 0022).

``FAXFHIR_SMS_PROVIDER`` picks one: ``simulated`` (no network, for local runs and
the public demo; message ids start with ``SIM``), ``twilio`` (Messages API), or
unset (confirmations can be approved but stay queued until a provider exists).
Phone numbers and message text are never logged by any provider.
"""

from __future__ import annotations

from collections.abc import Mapping

from faxfhir_core.providers import SMSProvider
from faxfhir_platform.sms.simulated import SimulatedSMS
from faxfhir_platform.sms.twilio import TwilioSettings, TwilioSMS, verify_twilio_signature

SMS_PROVIDERS = ("simulated", "twilio")


def build_sms_provider(env: Mapping[str, str]) -> SMSProvider | None:
    """The configured provider, or None. Unknown names and missing Twilio settings raise."""
    name = env.get("FAXFHIR_SMS_PROVIDER", "").strip().lower()
    if not name:
        return None
    if name == "simulated":
        return SimulatedSMS()
    if name == "twilio":
        sid = env.get("TWILIO_ACCOUNT_SID", "")
        token = env.get("TWILIO_AUTH_TOKEN", "")
        sender = env.get("FAXFHIR_SMS_FROM", "")
        if not (sid and token and sender):
            raise ValueError("twilio needs TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, FAXFHIR_SMS_FROM")
        return TwilioSMS(TwilioSettings(account_sid=sid, auth_token=token, from_number=sender))
    raise ValueError(f"FAXFHIR_SMS_PROVIDER must be one of {', '.join(SMS_PROVIDERS)}")


__all__ = [
    "SMS_PROVIDERS",
    "SimulatedSMS",
    "TwilioSMS",
    "TwilioSettings",
    "build_sms_provider",
    "verify_twilio_signature",
]
