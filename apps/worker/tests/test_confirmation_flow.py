"""Patient confirmation (F19), end to end without a real SMS provider (integration).

API (view, approve, resolve, reply webhook) plus the worker's confirmation
relay against scripted providers. Synthetic numbers in the 555 range only.
"""

from __future__ import annotations

import datetime as dt
import random
import urllib.parse
import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_api.main import create_app
from faxfhir_api.settings import Settings
from faxfhir_core.confirmation import SendOutcome
from faxfhir_core.providers import SMSError
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent, InboundDocument, PatientConfirmation
from faxfhir_platform.flags import WRITES_PAUSED, set_flag
from faxfhir_platform.sms import SimulatedSMS
from faxfhir_platform.sms.twilio import twilio_signature
from faxfhir_worker.confirmation_relay import ConfirmationRelay
from faxfhir_worker.relay import RelayResult

from .review_seed import result_json, seed, x

pytestmark = pytest.mark.integration

WEBHOOK_URL = "https://intake.example.test/v1/sms/twilio/inbound"
TOKEN = "test-twilio-token"


def phone() -> tuple[str, str]:
    """A fresh synthetic number: (as written on the fax, E.164)."""
    last4 = f"{random.randint(100, 199):04d}"
    return f"(413) 555-{last4}", f"+1413555{last4}"


@dataclass
class ScriptedSMS:
    """Raises the scripted errors in order, then accepts."""

    errors: list[Exception] = field(default_factory=list)
    calls: int = 0
    name: str = "scripted"

    def send(self, *, to_e164: str, body: str, client_reference: str) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return f"SM{uuid.uuid4().hex}"


def approved(
    env: dict[str, Any], factory: sessionmaker[Session], raw_phone: str | None
) -> uuid.UUID:
    patient: dict[str, Any] = {
        "given_name": x("Aurelia", y=0.10),
        "family_name": x("Quillfeather", y=0.14),
        "birth_date": x(dt.date(1961, 4, 2), "04/02/1961", y=0.18),
    }
    if raw_phone is not None:
        patient["phone"] = x(raw_phone, y=0.2)
    with session_scope(factory) as session:
        doc_id = seed(session, env["store"], result=result_json(patient=patient))
    with session_scope(factory) as session:
        doc = session.get(InboundDocument, doc_id)
        assert doc is not None
        version = doc.state_version
    response = env["http"].post(
        f"/v1/documents/{doc_id}/approve",
        json={"state_version": version, "patients": []},
        headers={**env["token"]("rev"), "Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 200, response.text
    return doc_id


def view(env: dict[str, Any], doc_id: uuid.UUID) -> dict[str, Any]:
    response = env["http"].get(f"/v1/documents/{doc_id}/confirmations", headers=env["token"]("rev"))
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def confirm(env: dict[str, Any], doc_id: uuid.UUID, key: str, who: str = "rev") -> Any:
    return env["http"].post(
        f"/v1/documents/{doc_id}/confirmations",
        json={"segment_no": 1},
        headers={**env["token"](who), "Idempotency-Key": key},
    )


def row(factory: sessionmaker[Session], key: str) -> PatientConfirmation:
    with session_scope(factory) as session:
        found = session.get(PatientConfirmation, uuid.UUID(key))
        assert found is not None
        session.expunge(found)
        return found


@pytest.fixture
def webhook(session_factory: sessionmaker[Session]) -> Any:
    app = create_app(
        Settings(
            migrate_on_start=False,
            sms_webhook_url=WEBHOOK_URL,
            twilio_auth_token=TOKEN,  # type: ignore[arg-type]
        ),
        session_factory=session_factory,
    )
    with TestClient(app) as http:

        def post(params: dict[str, str], *, signature: str | None = None) -> Any:
            sig = (
                signature if signature is not None else twilio_signature(TOKEN, WEBHOOK_URL, params)
            )
            return http.post(
                "/v1/sms/twilio/inbound",
                content=urllib.parse.urlencode(params),
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-Twilio-Signature": sig,
                },
            )

        yield post


def test_approve_send_and_reply(
    env: dict[str, Any], session_factory: sessionmaker[Session], webhook: Any
) -> None:
    raw, e164 = phone()
    doc_id = approved(env, session_factory, raw)
    body = view(env, doc_id)
    assert body["eligible"] is True
    assert body["segments"] == [
        {
            "segment_no": 1,
            "phone": f"(***) ***-{e164[-4:]}",
            "can_send": True,
            "blocked_reason": None,
        }
    ]
    assert "Aurelia" not in body["message"]
    assert body["message"].startswith("FaxToFHIR Demo Clinic:")
    assert e164 not in str(body)

    key = body["confirmation_id"]
    assert confirm(env, doc_id, key).json() == {"confirmation_id": key, "replayed": False}
    assert confirm(env, doc_id, key).json()["replayed"] is True
    second = confirm(env, doc_id, str(uuid.uuid4()))
    assert (second.status_code, second.json()["detail"]["reason"]) == (409, "already_requested")
    assert view(env, doc_id)["segments"][0]["blocked_reason"] == "already_requested"

    sms = SimulatedSMS()
    relay = ConfirmationRelay(session_factory=session_factory, sms=sms, worker_id="c1")
    assert relay.run_once() is RelayResult.WRITTEN
    assert relay.run_once() is RelayResult.IDLE
    assert [(m.to_e164, m.client_reference) for m in sms.sent] == [(e164, key)]
    (made,) = view(env, doc_id)["confirmations"]
    assert made["state"] == "sent"
    assert made["simulated"] is True
    assert made["sent_at"] is not None

    assert webhook({"From": e164, "Body": "Yes thanks", "MessageSid": "SM1"}).status_code == 200
    assert row(session_factory, key).reply == "confirmed"
    assert webhook({"From": e164, "Body": "STOP"}).status_code == 200
    assert row(session_factory, key).reply == "opted_out"

    # The opt-out blocks this number on any later referral.
    later = approved(env, session_factory, raw)
    assert view(env, later)["segments"][0]["blocked_reason"] == "opted_out"
    refused = confirm(env, later, str(uuid.uuid4()))
    assert (refused.status_code, refused.json()["detail"]["reason"]) == (422, "opted_out")

    with session_scope(session_factory) as session:
        actions = list(session.execute(select(AuditEvent.action)).scalars())
        assert {"confirmation.requested", "confirmation.sent", "confirmation.replied"} <= set(
            actions
        )
        assert verify_chain(session).ok
        details = " ".join(str(d) for d in session.execute(select(AuditEvent.detail)).scalars())
        assert e164[-7:] not in details
        assert "Yes thanks" not in details


def test_webhook_rejects_bad_signatures_and_ignores_unknown_numbers(
    env: dict[str, Any], session_factory: sessionmaker[Session], webhook: Any
) -> None:
    params = {"From": "+14135550999", "Body": "YES"}
    assert webhook(params, signature="bogus").status_code == 403
    assert webhook(params, signature="").status_code == 403
    response = webhook(params)
    assert response.status_code == 200
    assert response.text.endswith("<Response></Response>")
    closed = env["http"].post("/v1/sms/twilio/inbound", content="From=x")
    assert closed.status_code == 404  # no webhook URL configured on that app


def test_only_approved_referrals_with_a_valid_number(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    with session_scope(session_factory) as session:
        pending = seed(session, env["store"])
    first = view(env, pending)
    assert (first["eligible"], first["segments"]) == (False, [])
    refused = confirm(env, pending, str(uuid.uuid4()))
    assert (refused.status_code, refused.json()["detail"]["reason"]) == (409, "not_approved")

    no_phone = approved(env, session_factory, None)
    assert view(env, no_phone)["segments"][0]["blocked_reason"] == "no_phone"
    invalid = approved(env, session_factory, "555-0142")
    assert view(env, invalid)["segments"][0]["blocked_reason"] == "invalid_phone"
    assert confirm(env, invalid, str(uuid.uuid4())).status_code == 422

    missing = env["http"].get(
        f"/v1/documents/{uuid.uuid4()}/confirmations", headers=env["token"]("rev")
    )
    assert missing.status_code == 404


def test_failures_are_never_resent(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    raw, _ = phone()
    doc_id = approved(env, session_factory, raw)
    key = view(env, doc_id)["confirmation_id"]
    confirm(env, doc_id, key)

    # Never reached the provider: retried with backoff, then sent.
    sms = ScriptedSMS(errors=[SMSError(SendOutcome.NOT_SENT.value, "ConnectError")])
    relay = ConfirmationRelay(session_factory=session_factory, sms=sms, worker_id="c1")
    assert relay.run_once() is RelayResult.RETRY_SCHEDULED
    assert row(session_factory, key).last_error == "ConnectError"
    with session_scope(session_factory) as session:
        found = session.get(PatientConfirmation, uuid.UUID(key))
        assert found is not None
        found.next_attempt_at = func.now() - dt.timedelta(seconds=1)  # type: ignore[assignment]
    assert relay.run_once() is RelayResult.WRITTEN
    assert sms.calls == 2

    # Timeout: may have been sent, so parked for a person and never retried.
    raw2, _ = phone()
    doc2 = approved(env, session_factory, raw2)
    key2 = view(env, doc2)["confirmation_id"]
    confirm(env, doc2, key2)
    sms = ScriptedSMS(errors=[SMSError(SendOutcome.UNKNOWN.value, "ReadTimeout")])
    relay = ConfirmationRelay(session_factory=session_factory, sms=sms, worker_id="c1")
    assert relay.run_once() is RelayResult.UNKNOWN
    assert relay.run_once() is RelayResult.IDLE
    assert sms.calls == 1
    assert row(session_factory, key2).state == "unknown"
    assert view(env, doc2)["segments"][0]["blocked_reason"] == "already_requested"

    resolve = env["http"].post(
        f"/v1/confirmations/{key2}/resolve", json={"delivered": True}, headers=env["token"]("rev")
    )
    assert resolve.json() == {"confirmation_id": key2, "changed": True}
    assert row(session_factory, key2).state == "sent"
    again = env["http"].post(
        f"/v1/confirmations/{key2}/resolve", json={"delivered": False}, headers=env["token"]("rev")
    )
    assert again.json()["changed"] is False

    # Rejected by the provider: failed, and staff may approve a new one.
    raw3, _ = phone()
    doc3 = approved(env, session_factory, raw3)
    key3 = view(env, doc3)["confirmation_id"]
    confirm(env, doc3, key3)
    sms = ScriptedSMS(errors=[SMSError(SendOutcome.REJECTED.value, "Twilio21211")])
    relay = ConfirmationRelay(session_factory=session_factory, sms=sms, worker_id="c1")
    assert relay.run_once() is RelayResult.FAILED
    assert row(session_factory, key3).last_error == "Twilio21211"
    assert view(env, doc3)["segments"][0]["can_send"] is True

    # A provider bug (not an SMSError) is treated as unknown, never resent.
    raw4, _ = phone()
    doc4 = approved(env, session_factory, raw4)
    key4 = view(env, doc4)["confirmation_id"]
    confirm(env, doc4, key4)
    sms = ScriptedSMS(errors=[RuntimeError("boom")])
    relay = ConfirmationRelay(session_factory=session_factory, sms=sms, worker_id="c1")
    assert relay.run_once() is RelayResult.UNKNOWN
    assert row(session_factory, key4).last_error == "RuntimeError"


def test_crash_mid_send_parks_unknown_and_kill_switch_holds(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    raw, _ = phone()
    doc_id = approved(env, session_factory, raw)
    key = view(env, doc_id)["confirmation_id"]
    confirm(env, doc_id, key)

    with session_scope(session_factory) as session:
        set_flag(session, WRITES_PAUSED, True, actor="test")
    sms = SimulatedSMS()
    relay = ConfirmationRelay(session_factory=session_factory, sms=sms, worker_id="c1")
    assert relay.run_once() is RelayResult.PAUSED
    assert row(session_factory, key).state == "pending"
    with session_scope(session_factory) as session:
        set_flag(session, WRITES_PAUSED, False, actor="test")

    # A worker claimed it and died before recording the outcome.
    with session_scope(session_factory) as session:
        found = session.get(PatientConfirmation, uuid.UUID(key))
        assert found is not None
        found.state, found.locked_by, found.attempts = "sending", "dead-worker", 1
        found.locked_at = func.now() - dt.timedelta(hours=1)  # type: ignore[assignment]
    assert relay.run_once() is RelayResult.UNKNOWN
    assert row(session_factory, key).state == "unknown"
    assert row(session_factory, key).last_error == "LeaseExpired"
    assert relay.run_once() is RelayResult.IDLE
    assert sms.sent == []


def test_roles(env: dict[str, Any], session_factory: sessionmaker[Session]) -> None:
    raw, _ = phone()
    doc_id = approved(env, session_factory, raw)
    key = view(env, doc_id)["confirmation_id"]
    assert confirm(env, doc_id, key, who="nobody").status_code == 403
    assert (
        env["http"]
        .post(f"/v1/documents/{doc_id}/confirmations", json={"segment_no": 1})
        .status_code
        == 401
    )
