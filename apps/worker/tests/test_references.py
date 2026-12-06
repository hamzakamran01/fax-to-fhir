"""Reference data loaders for the validate stage. Synthetic files only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from faxfhir_core.validators.base import Status
from faxfhir_worker.references import build_npi_registry, load_icd10_codes

ORDER_LINES = [
    "00001 A00     0 Cholera                                                      Cholera",
    "00002 A000    1 Cholera due to Vibrio cholerae 01, biovar cholerae          Cholera",
    "00003 M1711   1 Unilateral primary osteoarthritis, right knee               OA knee",
]


def test_icd10_codes_unset_means_not_loaded() -> None:
    assert load_icd10_codes({}) is None


def test_icd10_codes_keep_billable_codes_only(tmp_path: Path) -> None:
    order = tmp_path / "icd10cm_order_test.txt"
    order.write_text("\n".join(ORDER_LINES), encoding="utf-8")
    codes = load_icd10_codes({"FAXFHIR_ICD10_ORDER_FILE": str(order)})
    assert codes == frozenset({"A000", "M1711"})


def test_icd10_file_without_codes_is_an_error(tmp_path: Path) -> None:
    empty = tmp_path / "empty.txt"
    empty.write_text("not an order file\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no billable codes"):
        load_icd10_codes({"FAXFHIR_ICD10_ORDER_FILE": str(empty)})


def test_npi_registry_modes(tmp_path: Path) -> None:
    assert build_npi_registry({}) is None
    stub = tmp_path / "nppes_stub.json"
    stub.write_text(
        json.dumps({"1234567893": {"first_name": "Robin", "last_name": "Quill"}}),
        encoding="utf-8",
    )
    check = build_npi_registry({"FAXFHIR_NPPES": "stub", "FAXFHIR_NPPES_STUB_FILE": str(stub)})
    assert check is not None
    assert check("1234567893", "Dr. Robin Quill").status is Status.OK
    assert check("1245319599", "Dr. Robin Quill").code == "not_registered"
    with pytest.raises(ValueError, match="STUB_FILE"):
        build_npi_registry({"FAXFHIR_NPPES": "stub"})
    with pytest.raises(ValueError, match="stub, http"):
        build_npi_registry({"FAXFHIR_NPPES": "carrier-pigeon"})
