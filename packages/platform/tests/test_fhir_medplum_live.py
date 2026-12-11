"""Contract test against a running Medplum (opt-in).

Runs with ``-m integration`` when ``FAXFHIR_MEDPLUM_CLIENT_ID`` and
``FAXFHIR_MEDPLUM_CLIENT_SECRET`` are set (``just medplum-bootstrap`` writes them to
``infra/.env.medplum``). It creates one synthetic Patient with a random name and
checks that the blocking queries find it and the matcher calls it ``existing``.
"""

from __future__ import annotations

import dataclasses
import os
import secrets
import string
from collections.abc import Iterator

import httpx
import pytest

from faxfhir_core.matching import MatchDecision, PatientFacts, match_patient
from faxfhir_core.patient_search import candidate_queries, merge_search_pages
from faxfhir_platform.fhir import MedplumClient, build_fhir_adapter

pytestmark = pytest.mark.integration


@pytest.fixture
def medplum() -> Iterator[MedplumClient]:
    env = {
        **os.environ,
        "FAXFHIR_MEDPLUM_BASE_URL": os.environ.get(
            "FAXFHIR_MEDPLUM_BASE_URL", "http://127.0.0.1:8103/"
        ),
    }
    client = build_fhir_adapter(env)
    if client is None:
        pytest.skip("Medplum client credentials not set")
    yield client
    client.close()


def _create(client: MedplumClient, resource: dict[str, object]) -> str:
    token = client._bearer()
    base = os.environ.get("FAXFHIR_MEDPLUM_BASE_URL", "http://127.0.0.1:8103/").rstrip("/")
    response = httpx.post(
        f"{base}/fhir/R4/{resource['resourceType']}",
        json=resource,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/fhir+json"},
        timeout=10,
    )
    response.raise_for_status()
    return str(response.json()["id"])


def test_blocking_queries_find_a_synthetic_patient(medplum: MedplumClient) -> None:
    # Unique and obviously synthetic; letters only, so the name prefix query applies.
    family = "Zz" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(10))
    patient_id = _create(
        medplum,
        {
            "resourceType": "Patient",
            "name": [{"use": "official", "given": ["Aurelia"], "family": family}],
            "birthDate": "1961-04-02",
            "gender": "female",
            "telecom": [{"system": "phone", "value": "617-555-0142"}],
        },
    )
    member = "W" + secrets.token_hex(4).upper()
    _create(
        medplum,
        {
            "resourceType": "Coverage",
            "status": "active",
            "beneficiary": {"reference": f"Patient/{patient_id}"},
            "payor": [{"display": "Synthetic Health Plan"}],
            "subscriberId": member,
        },
    )

    query = PatientFacts(
        given_name="Aurelia",
        family_name=family,
        birth_date=None,  # name-only path: the birth date query would hit other test runs
        phone_e164="+16175550142",
        member_id=member,
    )
    pages = [medplum.search("Patient", q) for q in candidate_queries(query)]
    outcome = merge_search_pages(pages, query_member_id=member)
    found = {c.fhir_id: c for c in outcome.candidates}
    assert patient_id in found
    assert found[patient_id].facts.member_id == member

    full = dataclasses.replace(query, birth_date=found[patient_id].facts.birth_date)
    result = match_patient(full, [found[patient_id]])
    assert result.decision is MatchDecision.EXISTING


def test_transaction_replay_creates_nothing_new(medplum: MedplumClient) -> None:
    """The F9 write contract: an approval bundle sent twice yields one set of resources."""
    import base64
    import datetime as dt
    import hashlib
    import uuid

    from faxfhir_core.fhir_bundle import ApprovalWrite, SegmentWrite, build_bundle
    from faxfhir_core.review import PatientChoice

    original = b"%PDF-1.7\n% synthetic contract test " + secrets.token_hex(8).encode()
    family = "Zz" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(10))
    key = uuid.uuid4()
    now = dt.datetime.now(dt.UTC)
    approval = ApprovalWrite(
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
                    "coverage.member_id": "M" + secrets.token_hex(5),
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
    )
    bundle = build_bundle(approval)
    first = medplum.transact(bundle=bundle, idempotency_key=str(key))
    second = medplum.transact(bundle=bundle, idempotency_key=str(key))
    assert first.created_count > 0
    assert second.created_count == 0
    assert dict(second.resource_ids) == dict(first.resource_ids)
    tagged = medplum.search("Provenance", {"_tag": f"urn:faxfhir:approval|{key}"})
    assert len(tagged) == 1


def test_outreach_replay_creates_nothing_new(medplum: MedplumClient) -> None:
    """The F13 write contract: a missing-information request sent twice is written once."""
    import datetime as dt
    import hashlib
    import uuid

    from faxfhir_core import outreach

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
    )
    bundle = outreach.build_outreach_bundle(write)
    first = medplum.transact(bundle=bundle, idempotency_key=str(write.request_id))
    second = medplum.transact(bundle=bundle, idempotency_key=str(write.request_id))
    assert first.created_count > 0
    assert second.created_count == 0
    assert dict(second.resource_ids) == dict(first.resource_ids)
    found = medplum.search(
        "CommunicationRequest", {"identifier": f"{outreach.OUTREACH_SYSTEM}|{write.request_id}"}
    )
    assert [r["status"] for r in found] == ["active"]
    tagged = medplum.search(
        "Provenance", {"_tag": f"{outreach.OUTREACH_TAG_SYSTEM}|{write.request_id}"}
    )
    assert len(tagged) == 1
