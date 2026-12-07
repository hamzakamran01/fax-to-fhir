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
