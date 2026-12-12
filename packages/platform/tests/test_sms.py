"""SMS providers (F19): Twilio against recorded exchanges, the simulated provider, the factory.

No test reaches Twilio; responses mirror the documented Messages API shapes.
"""

from __future__ import annotations

import urllib.parse

import httpx
import pytest

from faxfhir_core.confirmation import SendOutcome
from faxfhir_core.providers import SMSError, SMSProvider
from faxfhir_platform.sms import (
    SimulatedSMS,
    TwilioSettings,
    TwilioSMS,
    build_sms_provider,
    verify_twilio_signature,
)
from faxfhir_platform.sms.twilio import twilio_signature

SID = "AC00000000000000000000000000000000"
SETTINGS = TwilioSettings(account_sid=SID, auth_token="test-token", from_number="+14135550100")


def _client(handler: httpx.MockTransport, settings: TwilioSettings = SETTINGS) -> TwilioSMS:
    return TwilioSMS(settings, transport=handler, base_url="https://twilio.test/2010-04-01/")


def test_send_posts_the_form_and_returns_the_message_sid() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"sid": "SM" + "1" * 32, "status": "queued"})

    sid = _client(httpx.MockTransport(handler)).send(
        to_e164="+14135550142", body="hello", client_reference="ref-1"
    )
    assert sid == "SM" + "1" * 32
    request = seen[0]
    assert request.url.path == f"/2010-04-01/Accounts/{SID}/Messages.json"
    form = dict(urllib.parse.parse_qsl(request.content.decode()))
    assert form == {"To": "+14135550142", "Body": "hello", "From": "+14135550100"}
    assert request.headers["authorization"].startswith("Basic ")


def test_messaging_service_sender_and_status_callback() -> None:
    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(urllib.parse.parse_qsl(request.content.decode())))
        return httpx.Response(201, json={"sid": "SMabc"})

    settings = TwilioSettings(
        account_sid=SID,
        auth_token="t",
        from_number="MG" + "0" * 32,
        status_callback_url="https://example.test/v1/sms/twilio/status",
    )
    _client(httpx.MockTransport(handler), settings).send(
        to_e164="+14135550142", body="b", client_reference="r"
    )
    assert seen[0]["MessagingServiceSid"] == "MG" + "0" * 32
    assert "From" not in seen[0]
    assert seen[0]["StatusCallback"].endswith("/status")


@pytest.mark.parametrize(
    ("response", "outcome", "error_class"),
    [
        (
            httpx.Response(400, json={"code": 21211, "message": "Invalid 'To'"}),
            "rejected",
            "Twilio21211",
        ),
        (
            httpx.Response(400, json={"code": 21610, "message": "unsubscribed"}),
            "rejected",
            "Twilio21610",
        ),
        (httpx.Response(401, json={"code": 20003}), "rejected", "Twilio20003"),
        (httpx.Response(404, text="not json"), "rejected", "HTTPStatus404"),
        (httpx.Response(429, json={"code": 20429}), "unknown", "HTTPStatus429"),
        (httpx.Response(500, text="oops"), "unknown", "HTTPStatus500"),
        (httpx.Response(201, json={}), "unknown", "MissingMessageSid"),
    ],
)
def test_http_failures_map_to_outcomes(
    response: httpx.Response, outcome: str, error_class: str
) -> None:
    client = _client(httpx.MockTransport(lambda _: response))
    with pytest.raises(SMSError) as info:
        client.send(to_e164="+14135550142", body="b", client_reference="r")
    assert info.value.outcome == outcome
    assert info.value.error_class == error_class


@pytest.mark.parametrize(
    ("exc", "outcome"),
    [
        (httpx.ConnectError("refused"), SendOutcome.NOT_SENT),
        (httpx.ConnectTimeout("slow dns"), SendOutcome.NOT_SENT),
        (httpx.ReadTimeout("no answer"), SendOutcome.UNKNOWN),
        (httpx.RemoteProtocolError("reset"), SendOutcome.UNKNOWN),
    ],
)
def test_transport_failures_map_to_outcomes(exc: Exception, outcome: SendOutcome) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise exc

    with pytest.raises(SMSError) as info:
        _client(httpx.MockTransport(handler)).send(
            to_e164="+14135550142", body="b", client_reference="r"
        )
    assert info.value.outcome == outcome.value


def test_errors_and_repr_carry_no_number_body_or_token() -> None:
    client = _client(httpx.MockTransport(lambda _: httpx.Response(400, json={"code": 21211})))
    with pytest.raises(SMSError) as info:
        client.send(to_e164="+14135550142", body="secret body", client_reference="r")
    text = f"{info.value} {info.value.error_class} {SETTINGS!r}"
    for leaked in ("+14135550142", "secret body", "test-token"):
        assert leaked not in text


def test_webhook_signature_round_trip() -> None:
    url = "https://example.test/v1/sms/twilio/inbound"
    params = {"From": "+14135550142", "Body": "YES", "MessageSid": "SM1"}
    signature = twilio_signature("tok", url, params)
    assert verify_twilio_signature("tok", url, params, signature)
    assert not verify_twilio_signature("tok", url, {**params, "Body": "NO"}, signature)
    assert not verify_twilio_signature("other", url, params, signature)
    assert not verify_twilio_signature("", url, params, signature)
    assert not verify_twilio_signature("tok", url, params, "")


def test_simulated_provider_records_and_marks_ids() -> None:
    sms = SimulatedSMS()
    assert isinstance(sms, SMSProvider)
    first = sms.send(to_e164="+14135550142", body="b", client_reference="r1")
    second = sms.send(to_e164="+14135550142", body="b", client_reference="r2")
    assert first.startswith("SIM")
    assert first != second
    assert [m.client_reference for m in sms.sent] == ["r1", "r2"]


def test_factory() -> None:
    assert build_sms_provider({}) is None
    assert isinstance(build_sms_provider({"FAXFHIR_SMS_PROVIDER": "simulated"}), SimulatedSMS)
    twilio = build_sms_provider(
        {
            "FAXFHIR_SMS_PROVIDER": "twilio",
            "TWILIO_ACCOUNT_SID": SID,
            "TWILIO_AUTH_TOKEN": "t",
            "FAXFHIR_SMS_FROM": "+14135550100",
        }
    )
    assert isinstance(twilio, TwilioSMS)
    with pytest.raises(ValueError, match="twilio needs"):
        build_sms_provider({"FAXFHIR_SMS_PROVIDER": "twilio"})
    with pytest.raises(ValueError, match="must be one of"):
        build_sms_provider({"FAXFHIR_SMS_PROVIDER": "pigeon"})
