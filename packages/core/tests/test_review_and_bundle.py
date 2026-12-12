from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest

from faxfhir_core.fhir_bundle import (
    APPROVAL_TAG_SYSTEM,
    ApprovalWrite,
    SegmentWrite,
    build_bundle,
    bundle_hash,
    original_document_url,
    parse_transaction_response,
)
from faxfhir_core.review import (
    EDITABLE_FIELDS,
    EditError,
    PatientChoice,
    approval_problems,
    extracted_values,
    final_values,
    parse_edit,
)
from faxfhir_core.schemas import ExtractionResult

KEY = uuid.UUID("01900000-0000-7000-8000-000000000001")
PATIENT_UUID = uuid.UUID("01900000-0000-7000-8000-0000000000aa")

VALUES: dict[str, object] = {
    "patient.given_name": "Aurelia",
    "patient.family_name": "Quillfeather",
    "patient.birth_date": "1961-04-02",
    "patient.sex": "female",
    "patient.phone": "(413) 555-0142",
    "patient.address.line": "12 Elm St",
    "patient.address.city": "Springfield",
    "patient.address.state": "MA",
    "patient.address.postal_code": "01103",
    "coverage.payer_name": "Aetna",
    "coverage.member_id": "XQZ123456789",
    "coverage.group_number": "G-100",
    "referrer.name": "Dr. Synthetic Example",
    "referrer.npi": "1234567893",
    "referrer.practice": "Example Family Practice",
    "referrer.phone": "413-555-0100",
    "referrer.fax": "413-555-0101",
    "referral.specialty": "Cardiology",
    "referral.service": "Consult",
    "referral.reason_text": "Palpitations",
    "referral.reason_icd10": ["R00.2"],
    "referral.priority": "urgent",
}


def approval(*segments: SegmentWrite) -> ApprovalWrite:
    return ApprovalWrite(
        idempotency_key=KEY,
        approver_practitioner_id="pract-1",
        approved_at=dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.UTC),
        received_at=dt.datetime(2026, 12, 7, 9, 0, tzinfo=dt.UTC),
        document_sha256="a" * 64,
        content_type="application/pdf",
        size_bytes=1234,
        original_url="https://staff.example.test/api/v1/documents/d1/original",
        original_sha1_b64="2jmj7l5rSw0yVb/vlWAYkK/YBwk=",
        pipeline_version="0.0.0",
        pipeline_detail={"schema": "0.1.0", "prompt": "extract@1"},
        segments=segments or (SegmentWrite(1, VALUES, PatientChoice(), PATIENT_UUID),),  # type: ignore[arg-type]
    )


def by_type(bundle: dict[str, object]) -> dict[str, list[dict[str, object]]]:
    found: dict[str, list[dict[str, object]]] = {}
    for entry in bundle["entry"]:  # type: ignore[attr-defined]
        found.setdefault(entry["resource"]["resourceType"], []).append(entry)
    return found


# --------------------------------------------------------------------------- review


@pytest.mark.parametrize(
    ("path", "raw", "expected"),
    [
        ("patient.given_name", "  Aurelia   Mae ", "Aurelia Mae"),
        ("patient.given_name", "   ", None),
        ("patient.birth_date", "1961-04-02", "1961-04-02"),
        ("patient.sex", "Female", "female"),
        ("referral.priority", "STAT", "stat"),
        ("referral.reason_icd10", "r00.2; I10 ,I10", ["R00.2", "I10"]),
        ("referral.reason_icd10", [], None),
        ("coverage.member_id", None, None),
    ],
)
def test_parse_edit_normalizes(path: str, raw: object, expected: object) -> None:
    assert parse_edit(path, raw) == expected


@pytest.mark.parametrize(
    ("path", "raw", "code"),
    [
        ("patient.ssn", "x", "unknown_field"),
        ("patient.birth_date", "04/02/1961", "invalid_date"),
        ("patient.sex", "f", "invalid_sex"),
        ("referral.priority", "asap", "invalid_priority"),
        ("referral.reason_icd10", "12345", "invalid_icd10"),
        ("patient.given_name", 5, "expected_text"),
        ("patient.given_name", "x" * 501, "too_long"),
    ],
)
def test_parse_edit_rejects_with_codes(path: str, raw: object, code: str) -> None:
    with pytest.raises(EditError) as caught:
        parse_edit(path, raw)
    assert caught.value.code == code


def test_final_values_overlay_edits_on_model_values() -> None:
    empty = extracted_values(ExtractionResult())
    assert set(empty) == set(EDITABLE_FIELDS)
    assert all(v is None for v in empty.values())
    values = final_values(ExtractionResult(), {"patient.given_name": "Aurelia", "bogus": "x"})
    assert values["patient.given_name"] == "Aurelia"
    assert "bogus" not in values


def test_approval_problems() -> None:
    assert approval_problems(VALUES, PatientChoice()) == []  # type: ignore[arg-type]
    sparse = {"referral.service": "Consult"}
    assert approval_problems(sparse, PatientChoice()) == [
        "patient.given_name:required",
        "patient.family_name:required",
        "patient.birth_date:required",
    ]
    assert approval_problems(sparse, PatientChoice(existing_id="p9")) == []
    assert approval_problems({}, PatientChoice(existing_id="p9")) == [
        "referral:reason_or_service_required"
    ]


# --------------------------------------------------------------------------- bundle


def test_bundle_is_deterministic_and_fully_conditional() -> None:
    first, second = build_bundle(approval()), build_bundle(approval())
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert bundle_hash(first) == bundle_hash(second)
    assert first["type"] == "transaction"
    for entry in first["entry"]:
        assert entry["request"]["method"] == "POST"
        assert entry["request"]["ifNoneExist"]
        assert entry["fullUrl"].startswith("urn:uuid:")
        assert {"system": APPROVAL_TAG_SYSTEM, "code": str(KEY)} in entry["resource"]["meta"]["tag"]
    types = by_type(first)
    assert sorted(types) == sorted(
        [
            "Device",
            "Patient",
            "DocumentReference",
            "Organization",
            "Coverage",
            "Practitioner",
            "PractitionerRole",
            "ServiceRequest",
            "Task",
            "Provenance",
        ]
    )
    assert len(types["Organization"]) == 2  # payer and practice


def test_new_patient_uses_minted_identifier_never_demographics() -> None:
    patient = by_type(build_bundle(approval()))["Patient"][0]
    assert patient["request"]["ifNoneExist"] == f"identifier=urn:faxfhir:patient|{PATIENT_UUID}"
    resource = patient["resource"]
    assert resource["birthDate"] == "1961-04-02"
    assert resource["telecom"][0]["value"] == "+14135550142"


def test_original_fax_is_referenced_not_uploaded() -> None:
    """No Binary entry (it could not be conditional); the attachment points at our store."""
    bundle = build_bundle(approval())
    types = by_type(bundle)
    assert "Binary" not in types
    document = types["DocumentReference"][0]
    attachment = document["resource"]["content"][0]["attachment"]
    assert attachment == {
        "contentType": "application/pdf",
        "url": "https://staff.example.test/api/v1/documents/d1/original",
        "size": 1234,
        "hash": "2jmj7l5rSw0yVb/vlWAYkK/YBwk=",
        "title": "Faxed referral",
    }
    assert document["request"]["ifNoneExist"].startswith("identifier=urn:faxfhir:document-sha256|")


def test_original_document_url() -> None:
    doc = uuid.UUID("01900000-0000-7000-8000-0000000000dd")
    expected = f"https://staff.example.test/api/v1/documents/{doc}/original"
    assert original_document_url("https://staff.example.test/", doc) == expected
    assert original_document_url("https://staff.example.test", doc) == expected


def test_existing_patient_is_referenced_not_written() -> None:
    seg = SegmentWrite(1, VALUES, PatientChoice(existing_id="pat-77"), PATIENT_UUID)  # type: ignore[arg-type]
    bundle = build_bundle(approval(seg))
    types = by_type(bundle)
    assert "Patient" not in types
    sr = types["ServiceRequest"][0]["resource"]
    assert sr["subject"] == {"reference": "Patient/pat-77"}
    targets = [t["reference"] for t in types["Provenance"][0]["resource"]["target"]]
    assert "Patient/pat-77" not in targets


def test_service_request_mapping() -> None:
    types = by_type(build_bundle(approval()))
    sr = types["ServiceRequest"][0]["resource"]
    assert sr["priority"] == "urgent"
    assert sr["reasonCode"][0]["coding"] == [
        {"system": "http://hl7.org/fhir/sid/icd-10-cm", "code": "R00.2"}
    ]
    assert sr["reasonCode"][0]["text"] == "Palpitations"
    assert sr["code"]["text"] == "Cardiology - Consult"
    assert sr["requester"]["reference"] == types["PractitionerRole"][0]["fullUrl"]
    assert sr["insurance"][0]["reference"] == types["Coverage"][0]["fullUrl"]
    assert sr["supportingInfo"][0]["reference"] == types["DocumentReference"][0]["fullUrl"]
    practitioner = types["Practitioner"][0]
    assert practitioner["request"]["ifNoneExist"] == (
        "identifier=http://hl7.org/fhir/sid/us-npi|1234567893"
    )
    coverage = types["Coverage"][0]["resource"]
    assert coverage["subscriberId"] == "XQZ123456789"


def test_provenance_names_pipeline_and_approver_and_targets_everything() -> None:
    bundle = build_bundle(approval())
    types = by_type(bundle)
    prov = types["Provenance"][0]
    assert prov["request"]["ifNoneExist"] == f"_tag=urn:faxfhir:approval|{KEY}"
    resource = prov["resource"]
    agents = [a["who"]["reference"] for a in resource["agent"]]
    assert agents == [types["Device"][0]["fullUrl"], "Practitioner/pract-1"]
    targets = {t["reference"] for t in resource["target"]}
    expected = {
        e["fullUrl"]
        for e in bundle["entry"]
        if e["resource"]["resourceType"] not in ("Provenance", "Device")
    }
    assert targets == expected
    assert resource["entity"][0]["what"]["reference"] == types["DocumentReference"][0]["fullUrl"]


def test_sparse_segment_skips_coverage_and_requester_and_bad_npi_falls_back() -> None:
    sparse = {
        "patient.given_name": "A",
        "patient.family_name": "B",
        "patient.birth_date": "2000-01-01",
        "referral.service": "Consult",
        "referrer.name": "Dr. X",
        "referrer.npi": "12345",
    }
    bundle = build_bundle(approval(SegmentWrite(1, sparse, PatientChoice(), PATIENT_UUID)))
    types = by_type(bundle)
    assert "Coverage" not in types
    assert "PractitionerRole" not in types
    assert types["Practitioner"][0]["request"]["ifNoneExist"] == (
        f"identifier=urn:faxfhir:referrer|{KEY}:1"
    )
    assert types["ServiceRequest"][0]["resource"]["priority"] == "routine"


def test_two_segments_share_document_but_not_subject() -> None:
    other = dict(VALUES, **{"patient.given_name": "Bram"})
    bundle = build_bundle(
        approval(
            SegmentWrite(1, VALUES, PatientChoice(), PATIENT_UUID),  # type: ignore[arg-type]
            SegmentWrite(2, other, PatientChoice(), uuid.uuid4()),  # type: ignore[arg-type]
        )
    )
    types = by_type(bundle)
    assert len(types["DocumentReference"]) == 1
    assert "subject" not in types["DocumentReference"][0]["resource"]
    assert len(types["ServiceRequest"]) == 2
    assert len(types["Practitioner"]) == 1  # same NPI, one entry


def test_parse_transaction_response() -> None:
    bundle = build_bundle(approval())
    replies = []
    for i, entry in enumerate(bundle["entry"]):
        kind = entry["resource"]["resourceType"]
        replies.append(
            {
                "response": {
                    "status": "201 Created" if i % 2 else "200 OK",
                    "location": f"{kind}/id{i}/_history/1",
                }
            }
        )
    outcome = parse_transaction_response(
        bundle, {"resourceType": "Bundle", "type": "transaction-response", "entry": replies}
    )
    assert outcome.resource_ids[bundle["entry"][0]["fullUrl"]] == "Device/id0"
    assert outcome.created + outcome.existing == len(bundle["entry"])
    with pytest.raises(ValueError, match="shape"):
        parse_transaction_response(bundle, {"type": "transaction-response", "entry": []})


def test_staff_reference_by_identifier_for_servers_without_staff() -> None:
    import dataclasses

    from faxfhir_core.fhir_bundle import STAFF_SYSTEM, StaffReferences

    literal = build_bundle(approval())
    logical = build_bundle(
        dataclasses.replace(approval(), staff_references=StaffReferences.IDENTIFIER)
    )
    prov = by_type(logical)["Provenance"][0]["resource"]
    assert prov["agent"][1]["who"] == {
        "type": "Practitioner",
        "identifier": {"system": STAFF_SYSTEM, "value": "pract-1"},
    }
    # Only the approver reference differs; every conditional key stays the same.
    assert [e["request"] for e in literal["entry"]] == [e["request"] for e in logical["entry"]]
    assert "Practitioner/pract-1" not in json.dumps(logical)


def test_default_staff_reference_keeps_the_medplum_bundle_unchanged() -> None:
    from faxfhir_core.fhir_bundle import StaffReferences

    assert approval().staff_references is StaffReferences.LITERAL
    assert '"reference": "Practitioner/pract-1"' in json.dumps(build_bundle(approval()))
