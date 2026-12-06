"""Packet splitting rules (F3) and the classification output schema."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from faxfhir_core.classification import (
    PROMPT_ID,
    PROMPT_VERSION,
    PacketClassification,
    PageLabel,
    split_packet,
)
from faxfhir_core.prompts import load_prompt
from faxfhir_core.schemas import DocType as D


def labels(*spec: tuple[D, bool]) -> list[PageLabel]:
    return [
        PageLabel(page=i, doc_type=kind, confidence=0.9, starts_new_document=new)
        for i, (kind, new) in enumerate(spec, start=1)
    ]


def groups(spec: list[PageLabel]) -> list[tuple[D, tuple[int, ...]]]:
    segments, _ = split_packet(spec)
    return [(s.kind, s.pages) for s in segments]


def test_cover_referral_and_attachments_form_one_referral() -> None:
    spec = labels(
        (D.COVER_SHEET, True),
        (D.REFERRAL_FORM, True),
        (D.REFERRAL_FORM, False),
        (D.INSURANCE_CARD, True),
        (D.LAB_RESULT, True),
    )
    segments, page_map = split_packet(spec)
    assert [(s.kind, s.pages) for s in segments] == [(D.REFERRAL_FORM, (2, 3, 4, 5))]
    assert page_map == {1: None, 2: 1, 3: 1, 4: 1, 5: 1}


def test_two_patients_in_one_fax_are_two_referrals() -> None:
    spec = labels(
        (D.REFERRAL_FORM, True),
        (D.CLINICAL_NOTES, True),
        (D.REFERRAL_FORM, True),
        (D.INSURANCE_CARD, True),
    )
    assert groups(spec) == [(D.REFERRAL_FORM, (1, 2)), (D.REFERRAL_FORM, (3, 4))]


def test_referral_continuation_without_new_flag_stays_together() -> None:
    spec = labels((D.REFERRAL_FORM, True), (D.REFERRAL_FORM, False), (D.REFERRAL_FORM, False))
    assert groups(spec) == [(D.REFERRAL_FORM, (1, 2, 3))]


def test_attachments_before_the_referral_join_it() -> None:
    spec = labels((D.INSURANCE_CARD, True), (D.REFERRAL_FORM, True), (D.LAB_RESULT, True))
    assert groups(spec) == [(D.REFERRAL_FORM, (1, 2, 3))]


def test_orphan_attachments_form_their_own_segment() -> None:
    spec = labels((D.COVER_SHEET, True), (D.LAB_RESULT, True), (D.LAB_RESULT, False))
    assert groups(spec) == [(D.LAB_RESULT, (2, 3))]


def test_standalone_documents_split_on_type_change_or_new_flag() -> None:
    spec = labels(
        (D.REFILL_REQUEST, True),
        (D.REFILL_REQUEST, False),
        (D.REFILL_REQUEST, True),
        (D.RECORDS_REQUEST, False),
    )
    assert groups(spec) == [
        (D.REFILL_REQUEST, (1, 2)),
        (D.REFILL_REQUEST, (3,)),
        (D.RECORDS_REQUEST, (4,)),
    ]


def test_standalone_doc_closes_the_open_referral() -> None:
    spec = labels(
        (D.REFERRAL_FORM, True),
        (D.PRIOR_AUTH_DECISION, True),
        (D.LAB_RESULT, True),
    )
    # The lab result after a prior auth decision has no open referral: its own segment.
    assert groups(spec) == [
        (D.REFERRAL_FORM, (1,)),
        (D.PRIOR_AUTH_DECISION, (2,)),
        (D.LAB_RESULT, (3,)),
    ]


def test_junk_only_has_no_segments() -> None:
    segments, page_map = split_packet(labels((D.JUNK, True), (D.COVER_SHEET, True)))
    assert segments == []
    assert page_map == {1: None, 2: None}


def test_packet_schema_requires_pages_in_order() -> None:
    ok = PacketClassification(pages=labels((D.REFERRAL_FORM, True), (D.JUNK, True)))
    ok.check_page_count(2)
    with pytest.raises(ValueError, match="page count"):
        ok.check_page_count(3)
    with pytest.raises(ValidationError):
        PacketClassification(
            pages=[PageLabel(page=2, doc_type=D.JUNK, confidence=0.5, starts_new_document=True)]
        )
    with pytest.raises(ValidationError):
        PageLabel(page=1, doc_type=D.JUNK, confidence=1.5, starts_new_document=True)


def test_prompt_v1_ships_and_names_every_type() -> None:
    text = load_prompt(PROMPT_ID, PROMPT_VERSION)
    assert all(f"`{t.value}`" in text for t in D)
