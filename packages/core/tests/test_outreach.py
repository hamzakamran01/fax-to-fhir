"""Missing-information outreach: rules, letter and FHIR bundle (synthetic values only)."""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest

from faxfhir_core import outreach as o
from faxfhir_core.fhir_bundle import DOCUMENT_SYSTEM, NPI_SYSTEM
from faxfhir_core.review import FinalValue
from faxfhir_core.schemas import DocType

COMPLETE: dict[str, FinalValue] = {
    "patient.given_name": "Avery",
    "patient.family_name": "Synthetic",
    "patient.birth_date": "1980-02-03",
    "coverage.payer_name": "Example Health Plan",
    "coverage.member_id": "XZ123456789",
    "referrer.name": "Dr. Robin Example",
    "referrer.npi": "1234567893",
    "referrer.practice": "Example Family Medicine",
    "referrer.fax": "555-010-2000",
    "referral.specialty": "Cardiology",
    "referral.reason_text": "Palpitations",
    "referral.reason_icd10": ["R00.2"],
    "referral.priority": "urgent",
}
CLINIC = o.ClinicContact(name="Demo Clinic", phone="555-010-1000", fax="555-010-1001")
NOTES = [DocType.REFERRAL_FORM, DocType.CLINICAL_NOTES]


def without(*paths: str, **changes: FinalValue) -> dict[str, FinalValue]:
    values = {k: v for k, v in COMPLETE.items() if k not in paths}
    values.update(changes)
    return values


# ---------------------------------------------------------------------- rules


def test_a_complete_referral_needs_nothing() -> None:
    assert o.detect_missing(COMPLETE, attachments=NOTES) == ()


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (without("patient.birth_date"), (o.MissingItem.PATIENT_IDENTITY,)),
        (without("coverage.member_id"), (o.MissingItem.INSURANCE,)),
        (without("coverage.payer_name"), (o.MissingItem.INSURANCE,)),
        (without("referral.reason_text", "referral.reason_icd10"), (o.MissingItem.REASON,)),
        (without("referral.reason_text"), ()),  # the ICD-10 code is enough
        (without("referral.specialty"), (o.MissingItem.REQUESTED_SERVICE,)),
        (without("referral.specialty", **{"referral.service": "Echo"}), ()),
        (without("referrer.npi"), (o.MissingItem.REFERRER_NPI,)),
        (without(**{"coverage.member_id": ""}), (o.MissingItem.INSURANCE,)),
    ],
)
def test_each_rule(values: dict[str, FinalValue], expected: tuple[o.MissingItem, ...]) -> None:
    assert o.detect_missing(values, attachments=NOTES) == expected


def test_an_invalid_value_counts_as_missing() -> None:
    found = o.detect_missing(COMPLETE, invalid_paths={"referrer.npi"}, attachments=NOTES)
    assert found == (o.MissingItem.REFERRER_NPI,)


def test_clinical_notes_only_when_attachments_are_known() -> None:
    assert o.detect_missing(COMPLETE) == ()
    assert o.detect_missing(COMPLETE, attachments=[DocType.REFERRAL_FORM]) == (
        o.MissingItem.CLINICAL_NOTES,
    )


def test_items_come_in_letter_order() -> None:
    found = o.detect_missing({}, attachments=[])
    assert found == tuple(o.MissingItem)


def test_parse_items_orders_and_deduplicates() -> None:
    raw = ["clinical_notes", "insurance", "insurance"]
    assert o.parse_items(raw) == (o.MissingItem.INSURANCE, o.MissingItem.CLINICAL_NOTES)


@pytest.mark.parametrize(
    ("raw", "code"),
    [([], "items_required"), ("insurance", "items_required"), (["nope"], "unknown_item")],
)
def test_parse_items_refuses_bad_input(raw: object, code: str) -> None:
    with pytest.raises(ValueError, match=code):
        o.parse_items(raw)


# ---------------------------------------------------------------------- letter


def letter(values: dict[str, FinalValue], items: tuple[o.MissingItem, ...]) -> str:
    return o.draft_letter(
        values,
        items,
        clinic=CLINIC,
        received_on=dt.date(2026, 12, 1),
        today=dt.date(2026, 12, 2),
        reference="MI-ABCDEF12",
    )


def test_letter_lists_every_item_once_with_the_reference() -> None:
    items = (o.MissingItem.INSURANCE, o.MissingItem.CLINICAL_NOTES)
    text = letter(COMPLETE, items)
    assert "1. Insurance details" in text
    assert "2. Recent clinical notes" in text
    assert text.count("MI-ABCDEF12") == 2
    assert "Avery Synthetic, date of birth 1980-02-03" in text
    assert "To: Dr. Robin Example, Example Family Medicine" in text
    assert "Fax: 555-010-2000" in text
    assert chr(0x2014) not in text  # writing rule: no long dashes


def test_letter_without_names_or_fax_still_reads() -> None:
    text = letter({}, (o.MissingItem.PATIENT_IDENTITY,))
    assert "To: Referring provider" in text
    assert "not on the referral" in text
    assert "the patient named on your referral" in text


def test_letter_needs_items() -> None:
    with pytest.raises(ValueError, match="items_required"):
        letter(COMPLETE, ())


def test_parse_letter() -> None:
    assert o.parse_letter("  a\r\nb  ") == "a\nb"
    for bad, code in (
        ("", "letter_required"),
        (None, "letter_required"),
        ("x" * 4001, "letter_too_long"),
    ):
        with pytest.raises(ValueError, match=code):
            o.parse_letter(bad)


def test_reference_is_short_and_stable() -> None:
    rid = uuid.UUID("12345678-9abc-4def-8123-456789abcdef")
    assert o.request_reference(rid) == "MI-12345678"


# ---------------------------------------------------------------------- bundle


def write(values: dict[str, FinalValue] = COMPLETE) -> o.OutreachWrite:
    return o.OutreachWrite(
        request_id=uuid.UUID("0d6b2d1c-7f0e-4b8e-9b4a-2f8c1d3e4a5b"),
        requested_by="pract-1",
        requested_at=dt.datetime(2026, 12, 2, 10, 0, tzinfo=dt.UTC),
        values=values,
        items=(o.MissingItem.INSURANCE,),
        letter="letter text",
        document_sha256="ab" * 32,
        received_at=dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.UTC),
        content_type="application/pdf",
        size_bytes=1234,
        original_url="https://app.example/api/v1/documents/x/original",
        original_sha1_b64="c2hhMQ==",
    )


def by_type(bundle: dict[str, object]) -> dict[str, dict[str, object]]:
    entries = bundle["entry"]
    assert isinstance(entries, list)
    return {e["resource"]["resourceType"]: e for e in entries}


def test_bundle_is_deterministic_and_every_entry_is_conditional() -> None:
    first, second = o.build_outreach_bundle(write()), o.build_outreach_bundle(write())
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["type"] == "transaction"
    for entry in first["entry"]:
        assert entry["request"]["method"] == "POST"
        assert entry["request"]["ifNoneExist"]
        assert entry["resource"]["meta"]["tag"][0]["system"] == o.OUTREACH_TAG_SYSTEM


def test_communication_request_shape() -> None:
    entries = by_type(o.build_outreach_bundle(write()))
    request = entries["CommunicationRequest"]["resource"]
    assert request["status"] == "active"
    assert request["priority"] == "urgent"
    assert request["medium"][0]["coding"][0]["code"] == "FAXWRIT"
    assert request["payload"] == [{"contentString": "letter text"}]
    assert request["requester"] == {"reference": "Practitioner/pract-1"}
    assert [c["coding"][0]["code"] for c in request["reasonCode"]] == ["insurance"]
    assert request["about"] == [{"reference": entries["DocumentReference"]["fullUrl"]}]
    assert request["recipient"] == [{"reference": entries["Practitioner"]["fullUrl"]}]
    assert entries["Practitioner"]["resource"]["identifier"][0] == {
        "system": NPI_SYSTEM,
        "value": "1234567893",
    }
    provenance = entries["Provenance"]["resource"]
    assert provenance["target"] == [{"reference": entries["CommunicationRequest"]["fullUrl"]}]
    assert entries["Provenance"]["request"]["ifNoneExist"].startswith("_tag=urn:faxfhir:outreach|")


def test_document_reference_uses_the_referral_identity() -> None:
    entries = by_type(o.build_outreach_bundle(write()))
    doc = entries["DocumentReference"]
    assert doc["resource"]["identifier"] == [{"system": DOCUMENT_SYSTEM, "value": "ab" * 32}]
    assert doc["request"]["ifNoneExist"] == f"identifier={DOCUMENT_SYSTEM}|{'ab' * 32}"


def test_no_recipient_without_a_valid_looking_npi() -> None:
    entries = by_type(o.build_outreach_bundle(write(without("referrer.npi"))))
    assert "Practitioner" not in entries
    assert "recipient" not in entries["CommunicationRequest"]["resource"]


def test_unknown_priority_is_routine() -> None:
    entries = by_type(o.build_outreach_bundle(write(without("referral.priority"))))
    assert entries["CommunicationRequest"]["resource"]["priority"] == "routine"


def test_staff_reference_by_identifier_for_servers_without_staff() -> None:
    import dataclasses

    from faxfhir_core.fhir_bundle import STAFF_SYSTEM, StaffReferences

    logical = dataclasses.replace(write(), staff_references=StaffReferences.IDENTIFIER)
    entries = by_type(o.build_outreach_bundle(logical))
    expected = {
        "type": "Practitioner",
        "identifier": {"system": STAFF_SYSTEM, "value": "pract-1"},
    }
    assert entries["CommunicationRequest"]["resource"]["requester"] == expected
    assert entries["Provenance"]["resource"]["agent"][0]["who"] == expected
    assert "Practitioner/pract-1" not in json.dumps(o.build_outreach_bundle(logical))
