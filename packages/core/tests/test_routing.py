import datetime as dt

import pytest

from faxfhir_core.config import load_thresholds
from faxfhir_core.matching import MatchDecision, Thresholds
from faxfhir_core.routing import (
    FieldInput,
    assess_field,
    is_overdue,
    queue_sort_key,
    route_document,
    sla_due_at,
)
from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, Priority
from faxfhir_core.state import DocumentState
from faxfhir_core.validators import agreement
from faxfhir_core.validators.agreement import Agreement
from faxfhir_core.validators.base import Check, Status

RECEIVED = dt.datetime(2026, 12, 5, 9, 0, tzinfo=dt.UTC)
GOOD = Agreement(score=1.0, agrees=True, ocr_found=True)


def clean_fields() -> list[FieldInput]:
    return [
        FieldInput(p, has_value=True, model_confidence=0.97, check=Check(Status.OK, "ok"),
                   agreement=GOOD)
        for p in CRITICAL_FIELD_PATHS
    ]  # fmt: skip


def replace(fields: list[FieldInput], path: str, new: FieldInput) -> list[FieldInput]:
    return [new if f.field_path == path else f for f in fields]


def test_config_loads_and_matches_module_constants() -> None:
    cfg = load_thresholds()
    assert cfg.version == "5"
    assert cfg.ocr_agreement.agree_at == agreement.AGREE_THRESHOLD
    defaults = Thresholds()
    assert (cfg.matching.existing, cfg.matching.possible, cfg.matching.margin) == (
        defaults.existing,
        defaults.possible,
        defaults.margin,
    )


def test_clean_document_is_ready_for_review() -> None:
    decision = route_document(
        clean_fields(), received_at=RECEIVED, priority=None, match_decision=MatchDecision.NEW
    )
    assert decision.target is DocumentState.READY_FOR_REVIEW
    assert decision.reasons == ()
    assert decision.priority is Priority.ROUTINE
    assert decision.thresholds_version == "5"
    assert not any(f.highlight for f in decision.fields)


def test_missing_critical_field_needs_attention() -> None:
    fields = replace(
        clean_fields(),
        "coverage.member_id",
        FieldInput("coverage.member_id", has_value=False, model_confidence=0.0),
    )
    decision = route_document(fields, received_at=RECEIVED, priority=None, match_decision=None)
    assert decision.target is DocumentState.NEEDS_ATTENTION
    assert decision.reasons == ("coverage.member_id:missing",)


def test_unreported_critical_field_counts_as_missing() -> None:
    fields = [f for f in clean_fields() if f.field_path != "referrer.npi"]
    decision = route_document(fields, received_at=RECEIVED, priority=None, match_decision=None)
    assert "referrer.npi:missing" in decision.reasons


def test_invalid_validator_result_needs_attention() -> None:
    bad = FieldInput("referrer.npi", True, 0.99, Check(Status.INVALID, "bad_check_digit"), GOOD)
    decision = route_document(
        replace(clean_fields(), "referrer.npi", bad),
        received_at=RECEIVED,
        priority=None,
        match_decision=None,
    )
    assert decision.reasons == ("referrer.npi:invalid:bad_check_digit",)
    assert decision.target is DocumentState.NEEDS_ATTENTION


def test_a_near_match_that_does_not_agree_is_highlighted() -> None:
    near = Agreement(score=0.92, agrees=False, ocr_found=True)
    assessed = assess_field(
        FieldInput("coverage.member_id", True, 0.99, Check(Status.OK, "ok"), near)
    )
    assert assessed.highlight
    assert assessed.reason == "low_confidence"


@pytest.mark.parametrize(("sure", "highlight"), [(0.38, True), (0.5, False), (0.97, False)])
def test_an_ocr_guess_confirms_nothing(sure: float, highlight: bool) -> None:
    """The model may have copied the guess, so the two readings are not independent."""
    agreed = Agreement(score=1.0, agrees=True, ocr_found=True, ocr_confidence=sure)
    assessed = assess_field(
        FieldInput("coverage.member_id", True, 0.99, Check(Status.OK, "ok"), agreed)
    )
    assert assessed.highlight is highlight
    assert assessed.reason == ("low_confidence" if highlight else None)


def test_ocr_disagreement_lowers_confidence() -> None:
    disagree = Agreement(score=0.5, agrees=False, ocr_found=True)
    field = FieldInput("patient.family_name", True, 0.95, Check(Status.OK, "ok"), disagree)
    assessed = assess_field(field)
    assert assessed.confidence == pytest.approx(0.475)
    assert assessed.reason == "low_confidence"
    no_ocr = assess_field(
        FieldInput("patient.family_name", True, 0.95, None, Agreement(0.0, False, False))
    )
    assert no_ocr.agreement_factor == 0.5


def test_warning_lowers_but_non_critical_issue_does_not_block() -> None:
    warn = FieldInput("patient.address.postal_code", True, 0.95,
                      Check(Status.WARNING, "zip_state_mismatch"), GOOD)  # fmt: skip
    assessed = assess_field(warn)
    assert assessed.confidence == pytest.approx(0.665)
    assert assessed.highlight
    assert not assessed.critical
    decision = route_document(
        [*clean_fields(), warn], received_at=RECEIVED, priority=None, match_decision=None
    )
    assert decision.target is DocumentState.READY_FOR_REVIEW


def test_non_critical_invalid_is_reported_but_does_not_block() -> None:
    phone = FieldInput("patient.phone", True, 0.9, Check(Status.INVALID, "not_nanp"), GOOD)
    decision = route_document(
        [*clean_fields(), phone], received_at=RECEIVED, priority=None, match_decision=None
    )
    assert decision.reasons == ("patient.phone:invalid:not_nanp",)
    assert decision.target is DocumentState.READY_FOR_REVIEW


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"match_decision": MatchDecision.POSSIBLE_DUPLICATE}, "patient_match:possible_duplicate"),
        ({"match_decision": MatchDecision.INSUFFICIENT_DATA}, "patient_match:insufficient_data"),
        (
            {"classification_confidence": 0.5, "match_decision": None},
            "classification:low_confidence",
        ),
        ({"needs_refax": True, "match_decision": None}, "pages:needs_refax"),
    ],
)
def test_document_level_reasons_block(kwargs: dict[str, object], reason: str) -> None:
    decision = route_document(clean_fields(), received_at=RECEIVED, priority=None, **kwargs)  # type: ignore[arg-type]
    assert decision.reasons == (reason,)
    assert decision.target is DocumentState.NEEDS_ATTENTION


def test_sla_by_priority_and_queue_order() -> None:
    stat = sla_due_at(RECEIVED, Priority.STAT)
    urgent = sla_due_at(RECEIVED, Priority.URGENT)
    routine = sla_due_at(RECEIVED, Priority.ROUTINE)
    assert (stat - RECEIVED, urgent - RECEIVED, routine - RECEIVED) == (
        dt.timedelta(hours=2),
        dt.timedelta(hours=24),
        dt.timedelta(hours=72),
    )
    later = RECEIVED + dt.timedelta(hours=5)
    items = [
        (Priority.ROUTINE, routine, RECEIVED),
        (Priority.STAT, sla_due_at(later, Priority.STAT), later),
        (Priority.URGENT, urgent, RECEIVED),
        (Priority.STAT, stat, RECEIVED),
    ]
    ordered = sorted(items, key=lambda i: queue_sort_key(*i))
    assert [i[0] for i in ordered] == [Priority.STAT, Priority.STAT, Priority.URGENT,
                                        Priority.ROUTINE]  # fmt: skip
    assert ordered[0][2] == RECEIVED
    assert is_overdue(stat, RECEIVED + dt.timedelta(hours=3))
    assert not is_overdue(routine, RECEIVED + dt.timedelta(hours=3))


def test_sla_needs_aware_timestamps() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        sla_due_at(dt.datetime(2026, 1, 1), Priority.ROUTINE)  # noqa: DTZ001


def test_sla_status_badges() -> None:
    import datetime as _dt

    from faxfhir_core.routing import SlaStatus, sla_status

    due = _dt.datetime(2026, 12, 7, 12, 0, tzinfo=_dt.UTC)
    assert sla_status(due, due) is SlaStatus.OVERDUE
    assert sla_status(due, due - _dt.timedelta(minutes=59)) is SlaStatus.DUE_SOON
    assert sla_status(due, due - _dt.timedelta(hours=1)) is SlaStatus.DUE_SOON
    assert sla_status(due, due - _dt.timedelta(hours=2)) is SlaStatus.ON_TRACK
