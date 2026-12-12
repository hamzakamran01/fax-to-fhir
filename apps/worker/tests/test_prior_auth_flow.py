"""Prior auth packet (F18) through the API: checklist, determination, link (integration)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from faxfhir_core.prior_auth import parse_determination
from faxfhir_core.providers import OCRPage, OCRWord
from faxfhir_platform.audit import verify_chain
from faxfhir_platform.db.engine import session_scope
from faxfhir_platform.db.models import AuditEvent
from faxfhir_platform.prior_auth import save_determination

from .review_seed import seed

pytestmark = pytest.mark.integration

NOTICE = [
    "Date of notice: 12/01/2026",
    "Member: Quillfeather, Aurelia Member ID: XQZ123456789",
    "Requesting provider: Dr. Synthetic Example NPI: 1234567893",
    "Service: Cardiology consult Reference #: PA123456789",
    "Decision: DENIED",
]


def notice_page(lines: list[str]) -> OCRPage:
    words = []
    for row, line in enumerate(lines):
        x, y = 0.05, 0.05 + row * 0.04
        for token in line.split():
            words.append(OCRWord(token, 0.95, (x, y, x + 0.01 * len(token), y + 0.02)))
            x += 0.01 * len(token) + 0.01
    return OCRPage(page=2, words=words, engine="t", engine_version="1")


def setup_docs(env: dict[str, Any], factory: sessionmaker[Session]) -> tuple[uuid.UUID, uuid.UUID]:
    """A referral document, and a second document whose segment 2 is a denial."""
    with session_scope(factory) as session:
        referral = seed(session, env["store"])
        notice = seed(session, env["store"])
        session.flush()
        save_determination(
            session,
            document_id=notice,
            segment_no=2,
            determination=parse_determination([notice_page(NOTICE)]),
        )
    return referral, notice


def test_referral_checklist_without_a_determination(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    referral, _ = setup_docs(env, session_factory)
    body = env["http"].get(f"/v1/documents/{referral}/prior-auth", headers=env["token"]("rev"))
    assert body.status_code == 200
    (segment,) = body.json()["referrals"]
    items = {i["item"]: i for i in segment["checklist"]}
    assert items["coverage"]["status"] == "met"
    assert items["ordering_provider"]["status"] == "met"
    assert "peer_to_peer" not in items
    assert segment["determinations"] == []
    assert body.json()["determinations"] == []


def test_determination_suggests_the_referral_and_staff_link_it(
    env: dict[str, Any], session_factory: sessionmaker[Session]
) -> None:
    referral, notice = setup_docs(env, session_factory)
    http, rev = env["http"], env["token"]("rev")

    view = http.get(f"/v1/documents/{notice}/prior-auth", headers=rev).json()
    (det,) = view["determinations"]
    assert det["segment_no"] == 2
    assert det["fields"]["outcome"]["value"] == "denied"
    assert det["fields"]["reference_number"]["evidence"]["raw_text"] == "PA123456789"
    assert det["link"] is None
    best = det["candidates"][0]
    assert (best["document_id"], best["segment_no"], best["strong"]) == (str(referral), 1, True)
    assert set(best["reasons"]) == {"member_id", "name", "requesting_provider"}

    linked = http.put(
        f"/v1/documents/{notice}/prior-auth/2/link",
        json={"referral_document_id": str(referral), "referral_segment_no": 1},
        headers=rev,
    )
    assert linked.status_code == 200
    assert linked.json()["link"]["document_id"] == str(referral)
    again = http.put(
        f"/v1/documents/{notice}/prior-auth/2/link",
        json={"referral_document_id": str(referral), "referral_segment_no": 1},
        headers=rev,
    )
    assert again.status_code == 200

    checklist = http.get(f"/v1/documents/{referral}/prior-auth", headers=rev).json()
    (segment,) = checklist["referrals"]
    items = {i["item"]: i["status"] for i in segment["checklist"]}
    assert items["additional_information"] == "missing"
    assert items["peer_to_peer"] == "missing"
    assert segment["ready"] is False
    assert segment["determinations"][0]["outcome"] == "denied"

    assert http.delete(f"/v1/documents/{notice}/prior-auth/2/link", headers=rev).status_code == 200
    after = http.get(f"/v1/documents/{referral}/prior-auth", headers=rev).json()
    assert after["referrals"][0]["determinations"] == []

    with session_scope(session_factory) as session:
        actions = list(
            session.execute(
                select(AuditEvent.action, AuditEvent.detail)
                .where(AuditEvent.action.like("prior_auth.%"))
                .order_by(AuditEvent.seq)
            )
        )
        assert [a for a, _ in actions] == ["prior_auth.linked", "prior_auth.unlinked"]
        assert actions[0][1]["outcome"] == "denied"
        assert "Quillfeather" not in str(actions)
        assert verify_chain(session).ok


def test_link_errors(env: dict[str, Any], session_factory: sessionmaker[Session]) -> None:
    referral, notice = setup_docs(env, session_factory)
    http, rev = env["http"], env["token"]("rev")
    url = f"/v1/documents/{notice}/prior-auth"
    cases = [
        (f"{url}/2/link", {"referral_document_id": str(notice), "referral_segment_no": 1}, 422),
        (
            f"{url}/2/link",
            {"referral_document_id": str(uuid.uuid4()), "referral_segment_no": 1},
            422,
        ),
        (f"{url}/9/link", {"referral_document_id": str(referral), "referral_segment_no": 1}, 404),
        (f"{url}/2/link", {"referral_document_id": str(referral), "referral_segment_no": 0}, 422),
    ]
    for path, body, status in cases:
        assert http.put(path, json=body, headers=rev).status_code == status, path
    assert http.get(f"/v1/documents/{uuid.uuid4()}/prior-auth", headers=rev).status_code == 404
    assert http.get(url).status_code == 401
