import pytest
from pydantic import ValidationError

from faxfhir_core.schemas.extraction import (
    CRITICAL_FIELD_PATHS,
    SCHEMA_VERSION,
    BoundingBox,
    Evidence,
    Extracted,
    ExtractionResult,
)

EVIDENCE = Evidence(page=1, bbox=BoundingBox(x0=0.1, y0=0.1, x1=0.3, y1=0.12), raw_text="Doe")


def test_empty_result_is_valid_and_versioned() -> None:
    result = ExtractionResult()
    assert result.schema_version == SCHEMA_VERSION
    assert result.patient.family_name.value is None


def test_value_with_evidence_is_valid() -> None:
    field = Extracted[str](value="Doe", confidence=0.9, evidence=EVIDENCE)
    assert field.value == "Doe"


def test_value_without_evidence_is_rejected() -> None:
    with pytest.raises(ValidationError, match="evidence or nothing"):
        Extracted[str](value="Doe", confidence=0.9)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ExtractionResult.model_validate({"patient": {"ssn": {"value": None}}})


def test_critical_paths_resolve_on_the_schema() -> None:
    result = ExtractionResult()
    for path in CRITICAL_FIELD_PATHS:
        obj: object = result
        for part in path.split("."):
            obj = getattr(obj, part)
        assert isinstance(obj, Extracted)


def test_json_schema_is_exportable() -> None:
    schema = ExtractionResult.model_json_schema()
    assert "patient" in schema["properties"]
