"""Contract tests against a running HAPI FHIR server (opt-in, PLAN 5.1).

Runs with ``-m integration`` when ``FAXFHIR_HAPI_BASE_URL`` is set, for example
``just hapi-up`` then ``FAXFHIR_HAPI_BASE_URL=http://127.0.0.1:8090/fhir/``. The
same write contract as Medplum's: an approval bundle sent twice creates nothing
the second time, also when the copies race each other, and the approver is a
logical reference because HAPI holds no staff Practitioners.
"""

from __future__ import annotations

import base64
import dataclasses
import datetime as dt
import hashlib
import os
import secrets
import string
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest

from faxfhir_core import outreach
from faxfhir_core.fhir_bundle import (
    APPROVAL_TAG_SYSTEM,
    ApprovalWrite,
    SegmentWrite,
    build_bundle,
    staff_references_for,
)
from faxfhir_core.matching import MatchDecision, PatientFacts, match_patient
from faxfhir_core.patient_search import candidate_queries, merge_search_pages
from faxfhir_core.review import PatientChoice
from faxfhir_platform.fhir import FHIRUnavailableError, HapiClient, build_fhir_adapter

pytestmark = pytest.mark.integration


@pytest.fixture
def hapi() -> Iterator[HapiClient]:
    client = build_fhir_adapter({**os.environ, "FAXFHIR_FHIR_TARGET": "hapi"})
    if client is None:
        pytest.skip("FAXFHIR_HAPI_BASE_URL not set")
    assert isinstance(client, HapiClient)
    yield client
    client.close()


def _family() -> str:
    return "Zz" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(10))


def _approval(hapi: HapiClient, family: str, member: str) -> ApprovalWrite:
    original = b"%PDF-1.7\n% synthetic contract test " + secrets.token_hex(8).encode()
    key = uuid.uuid4()
    now = dt.datetime.now(dt.UTC)
    return ApprovalWrite(
        idempotency_key=key,
        approver_practitioner_id="contract-test",
        approved_at=now,
        received_at=now,
        document_sha256=hashlib.sha256(original).hexdigest(),
        content_type="application/pdf",
        size_bytes=len(original),
        original_url=f"https://staff.example.test/api/v1/documents/{key}/original",
        original_sha1_b64=base64.b64encode(hashlib.sha1(original).digest()).decode(),  # noqa: S324
        pipeline_version="contract",
        segments=[
            SegmentWrite(
                1,
                {
                    "patient.given_name": "Contract",
                    "patient.family_name": family,
                    "patient.birth_date": "1970-01-01",
                    "coverage.payer_name": "Aetna",
                    "coverage.member_id": member,
                    "referrer.name": "Dr Contract",
                    "referrer.npi": "1234567893",
                    "referrer.practice": "Contract Practice",
                    "referral.service": "Consult",
                    "referral.reason_icd10": ["R00.2"],
                },
                PatientChoice(),
                uuid.uuid4(),
            )
        ],
        staff_references=staff_references_for(hapi),
    )


def test_transaction_replay_creates_nothing_new(hapi: HapiClient) -> None:
    approval = _approval(hapi, _family(), "M" + secrets.token_hex(5))
    bundle = build_bundle(approval)
    key = str(approval.idempotency_key)
    first = hapi.transact(bundle=bundle, idempotency_key=key)
    second = hapi.transact(bundle=bundle, idempotency_key=key)
    # Device, referrer and payer may already exist from earlier runs: never re-created.
    assert first.created_count > 0
    assert second.created_count == 0
    assert dict(second.resource_ids) == dict(first.resource_ids)
    (provenance,) = hapi.search("Provenance", {"_tag": f"{APPROVAL_TAG_SYSTEM}|{key}"})
    assert provenance["agent"][1]["who"]["identifier"]["value"] == "contract-test"


def test_racing_replays_still_write_once(hapi: HapiClient) -> None:
    """Two relays holding the same write after a lease takeover, at the same moment."""
    approval = _approval(hapi, _family(), "M" + secrets.token_hex(5))
    bundle = build_bundle(approval)
    key = str(approval.idempotency_key)
    hapi.transact(bundle=bundle, idempotency_key=key)  # the first write landed
    with ThreadPoolExecutor(max_workers=6) as pool:
        replays = list(
            pool.map(lambda _: hapi.transact(bundle=bundle, idempotency_key=key), range(6))
        )
    assert {r.created_count for r in replays} == {0}
    assert len(hapi.search("Provenance", {"_tag": f"{APPROVAL_TAG_SYSTEM}|{key}"})) == 1


def test_written_patient_is_found_by_the_matcher(hapi: HapiClient) -> None:
    family, member = _family(), "W" + secrets.token_hex(4).upper()
    approval = _approval(hapi, family, member)
    result = hapi.transact(bundle=build_bundle(approval), idempotency_key="match")
    patient_id = next(v for v in result.resource_ids.values() if v.startswith("Patient/"))

    query = PatientFacts(
        given_name="Contract",
        family_name=family,
        birth_date=None,
        phone_e164=None,  # shared by other runs; name prefix and member id are unique
        member_id=member,
    )
    pages = [hapi.search("Patient", q) for q in candidate_queries(query)]
    outcome = merge_search_pages(pages, query_member_id=member)
    found = {c.fhir_id: c for c in outcome.candidates}
    fhir_id = patient_id.split("/", 1)[1]
    assert fhir_id in found
    full = dataclasses.replace(query, birth_date=found[fhir_id].facts.birth_date)
    assert match_patient(full, [found[fhir_id]]).decision is MatchDecision.EXISTING


def test_outreach_replay_creates_nothing_new(hapi: HapiClient) -> None:
    now = dt.datetime.now(dt.UTC)
    write = outreach.OutreachWrite(
        request_id=uuid.uuid4(),
        requested_by="contract-test",
        requested_at=now,
        values={"referrer.npi": "1234567893", "referrer.name": "Dr Contract"},
        items=(outreach.MissingItem.INSURANCE,),
        letter="Synthetic contract letter",
        document_sha256=hashlib.sha256(secrets.token_bytes(16)).hexdigest(),
        received_at=now,
        content_type="application/pdf",
        size_bytes=10,
        original_url="https://staff.example.test/api/v1/documents/x/original",
        original_sha1_b64="c2hhMQ==",
        staff_references=staff_references_for(hapi),
    )
    bundle = outreach.build_outreach_bundle(write)
    first = hapi.transact(bundle=bundle, idempotency_key=str(write.request_id))
    second = hapi.transact(bundle=bundle, idempotency_key=str(write.request_id))
    assert first.created_count > 0
    assert second.created_count == 0
    found = hapi.search(
        "CommunicationRequest", {"identifier": f"{outreach.OUTREACH_SYSTEM}|{write.request_id}"}
    )
    assert [r["status"] for r in found] == ["active"]


def test_racing_first_writes_create_once_and_losers_retry(hapi: HapiClient) -> None:
    """Overlapping first writes (a lease takeover while the first send is in flight).

    HAPI keeps one copy and answers 409 to the losers; 409 is retryable, and the
    retry is a replay that creates nothing (ADR 0020).
    """
    approval = _approval(hapi, _family(), "M" + secrets.token_hex(5))
    bundle = build_bundle(approval)
    key = str(approval.idempotency_key)

    def send(_: int) -> int | str:
        try:
            return hapi.transact(bundle=bundle, idempotency_key=key).created_count
        except FHIRUnavailableError:
            return "retry"

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(send, range(4)))
    created = [o for o in outcomes if isinstance(o, int) and o > 0]
    assert len(created) == 1
    assert set(outcomes) <= {created[0], 0, "retry"}
    assert hapi.transact(bundle=bundle, idempotency_key=key).created_count == 0
    assert len(hapi.search("Provenance", {"_tag": f"{APPROVAL_TAG_SYSTEM}|{key}"})) == 1
