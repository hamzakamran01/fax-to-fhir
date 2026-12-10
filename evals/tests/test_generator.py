"""Generator part 1: identities, Synthea loading, cases and ground truth."""

from __future__ import annotations

import datetime as dt
import random
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from faxfhir_core.reference.payers import matches_member_id_pattern, normalize_payer, payer_by_id
from faxfhir_core.schemas import CRITICAL_FIELD_PATHS, DocType, Sex
from faxfhir_core.validators.npi import is_valid_npi
from faxfhir_evals.cli import main
from faxfhir_evals.generator.cases import build_cases, read_cases, write_cases
from faxfhir_evals.generator.identities import fictional_phone, make_providers, member_id
from faxfhir_evals.generator.reasons import CATALOG, pick_reason
from faxfhir_evals.generator.synthea import (
    SyntheaVersionError,
    check_jar,
    clean_name,
    load_patients,
    synthea_command,
)
from faxfhir_evals.ground_truth import DocumentTruth, PageTruth

# A few rows in Synthea's CSV shape. All values are invented for the test.
PATIENTS_CSV = """Id,BIRTHDATE,DEATHDATE,SSN,DRIVERS,PASSPORT,PREFIX,FIRST,MIDDLE,LAST,SUFFIX,MAIDEN,MARITAL,RACE,ETHNICITY,GENDER,BIRTHPLACE,ADDRESS,CITY,STATE,COUNTY,FIPS,ZIP,LAT,LON,HEALTHCARE_EXPENSES,HEALTHCARE_COVERAGE,INCOME
p-1,1961-04-02,,999-00-0001,,,Mrs.,Aurelia123,Mae45,Quillfeather67,,,M,white,nonhispanic,F,Boston  Massachusetts  US,12 Test Lane,Springfield,Massachusetts,X,,01103,0,0,0,0,0
p-2,2018-09-30,,999-00-0002,,,,Tobin9,,O'Marlow88,,,,asian,nonhispanic,M,Boston  Massachusetts  US,4 Sample Rd Unit 2,Worcester,Massachusetts,X,,00000,0,0,0,0,0
p-3,1940-01-01,2020-01-01,999-00-0003,,,,Gone1,,Away2,,,,white,nonhispanic,M,X,1 Old St,Salem,Massachusetts,X,,01970,0,0,0,0,0
p-4,1990-12-12,,999-00-0004,,,,Imani5,,Brightwater6,,,,black,nonhispanic,F,X,77 Example Ave,Lowell,Massachusetts,X,,01852,0,0,0,0,0
"""
PAYERS_CSV = """Id,NAME,OWNERSHIP
pay-bcbs,Blue Cross Blue Shield,PRIVATE
pay-mcr,Medicare,GOVERNMENT
pay-none,NO_INSURANCE,NO_INSURANCE
"""
TRANSITIONS_CSV = """PATIENT,MEMBERID,START_DATE,END_DATE,PAYER,SECONDARY_PAYER,PLAN_OWNERSHIP,OWNER_NAME
p-1,m,2019-01-01T00:00:00Z,2020-01-01T00:00:00Z,pay-bcbs,,,
p-1,m,2024-01-01T00:00:00Z,2026-01-01T00:00:00Z,pay-mcr,,,
p-2,m,2019-01-01T00:00:00Z,2026-01-01T00:00:00Z,pay-bcbs,,,
p-4,m,2019-01-01T00:00:00Z,2026-01-01T00:00:00Z,pay-none,,,
"""


@pytest.fixture
def csv_dir() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        (root / "patients.csv").write_text(PATIENTS_CSV, encoding="utf-8")
        (root / "payers.csv").write_text(PAYERS_CSV, encoding="utf-8")
        (root / "payer_transitions.csv").write_text(TRANSITIONS_CSV, encoding="utf-8")
        yield root


def test_providers_have_valid_unique_npis_and_fictional_phones() -> None:
    providers = make_providers(random.Random(1), 50)
    assert len({p.npi for p in providers}) == 50
    assert all(is_valid_npi(p.npi) for p in providers)
    assert all(re.fullmatch(r"\(\d{3}\) 555-01\d\d", p.fax) for p in providers)


def test_identities_are_reproducible_from_seed() -> None:
    assert make_providers(random.Random(7), 5) == make_providers(random.Random(7), 5)
    assert fictional_phone(random.Random(3)) == fictional_phone(random.Random(3))


def test_member_ids_follow_payer_patterns() -> None:
    rng = random.Random(5)
    for payer_id in ("payer:aetna", "payer:bcbs", "payer:medicare", "payer:anthem"):
        payer = payer_by_id(payer_id)
        assert matches_member_id_pattern(member_id(rng, payer), payer.member_id_pattern)


def test_catalog_codes_look_like_icd10cm_and_ages_fit() -> None:
    icd10 = re.compile(r"^[A-TV-Z]\d[0-9A-Z](\.[0-9A-Z]{1,4})?$")
    assert all(icd10.match(code) for reason in CATALOG for code in reason.icd10)
    rng = random.Random(0)
    for age in (2, 15, 50, 85):
        reason = pick_reason(rng, age)
        assert reason.min_age <= age <= reason.max_age


def test_clean_name_strips_synthea_digits() -> None:
    assert clean_name("Wilfredo622") == "Wilfredo"
    assert clean_name("O'Kon112") == "O'Kon"


def test_load_patients(csv_dir: Path) -> None:
    patients = load_patients(csv_dir)
    assert [p.id for p in patients] == ["p-1", "p-2", "p-4"]  # deceased p-3 skipped
    first, child, uninsured = patients
    assert (first.given_name, first.middle_name, first.family_name) == (
        "Aurelia",
        "Mae",
        "Quillfeather",
    )
    assert (first.sex, first.state, first.postal_code) == (Sex.FEMALE, "MA", "01103")
    assert first.payer is not None
    assert first.payer.id == "payer:medicare"  # latest transition wins
    assert child.family_name == "O'Marlow"
    assert child.age_on(dt.date(2026, 12, 1)) == 8
    assert uninsured.payer is None


def test_cases_are_reproducible_and_consistent(csv_dir: Path) -> None:
    patients = load_patients(csv_dir)
    cases, providers = build_cases(seed=11, patients=patients, count=9)
    again, _ = build_cases(seed=11, patients=patients, count=9)
    assert cases == again
    assert len({c.case_id for c in cases}) == 9
    npis = {p.npi for p in providers}
    for case in cases:
        assert case.referrer.npi in npis
        assert case.patient.postal_code != "00000"
        if case.coverage.payer_id is None:
            assert case.coverage.member_id is None
        else:
            assert case.coverage.payer_name is not None
            payer = normalize_payer(case.coverage.payer_name)
            assert payer is not None
            assert payer.id == case.coverage.payer_id
        values = case.field_values()
        assert set(CRITICAL_FIELD_PATHS) <= set(values)


def test_write_and_read_round_trip(csv_dir: Path) -> None:
    cases, providers = build_cases(seed=2, patients=load_patients(csv_dir), count=4)
    with tempfile.TemporaryDirectory() as name:
        out = Path(name)
        write_cases(out, cases, providers)
        assert read_cases(out / "cases.jsonl") == cases
        assert (out / "nppes_stub.json").read_text(encoding="utf-8").count('"npi"') == 40


def test_document_truth_validation(csv_dir: Path) -> None:
    (case,) = build_cases(seed=3, patients=load_patients(csv_dir), count=1)[0]
    pages = (
        PageTruth(page_no=1, doc_type=DocType.COVER_SHEET, case_id=None),
        PageTruth(page_no=2, doc_type=DocType.REFERRAL_FORM, case_id=case.case_id),
    )
    doc = DocumentTruth(
        document_id="d1", tier="clean", layout="a", seed=3, pages=pages, cases=(case,)
    )
    assert doc.pages[1].case_id == case.case_id
    with pytest.raises(ValueError, match="numbered"):
        DocumentTruth(
            document_id="d", tier="clean", layout="a", seed=3, pages=pages[1:], cases=(case,)
        )
    with pytest.raises(ValueError, match="unknown cases"):
        DocumentTruth(document_id="d", tier="clean", layout="a", seed=3, pages=pages, cases=())
    with pytest.raises(ValueError, match="critical field"):
        DocumentTruth(
            document_id="d",
            tier="clean",
            layout="a",
            seed=3,
            pages=pages,
            cases=(case,),
            expected_missing=("patient.phone",),
        )


def test_synthea_command_is_reproducible() -> None:
    command = synthea_command(jar=Path("s.jar"), out_dir=Path("out"), population=10, seed=42)
    assert command[:3] == ["java", "-jar", "s.jar"]
    assert command[command.index("-s") + 1] == "42"
    assert command[command.index("-cs") + 1] == "42"
    # Without these Synthea uses the current moment and every patient changes.
    assert command[command.index("-r") + 1] == "20261201"
    assert command[command.index("-e") + 1] == "20261201"
    with pytest.raises(ValueError, match="positive"):
        synthea_command(jar=Path("s.jar"), out_dir=Path("o"), population=0, seed=1)


def test_other_synthea_builds_are_refused() -> None:
    with tempfile.TemporaryDirectory() as name:
        jar = Path(name) / "synthea.jar"
        jar.write_bytes(b"another build")
        with pytest.raises(SyntheaVersionError, match="is not Synthea"):
            check_jar(jar)


def test_patient_order_does_not_follow_the_csv(csv_dir: Path) -> None:
    expected = load_patients(csv_dir)
    source = csv_dir / "patients.csv"
    original = source.read_text(encoding="utf-8")
    header, *rows = original.splitlines()
    try:
        source.write_text("\n".join([header, *reversed(rows)]) + "\n", encoding="utf-8")
        assert load_patients(csv_dir) == expected
    finally:
        source.write_text(original, encoding="utf-8")


def test_cli_generate_from_existing_csv(csv_dir: Path) -> None:
    with tempfile.TemporaryDirectory() as name:
        out = Path(name)
        code = main(
            [
                "generate",
                "--seed",
                "5",
                "--cases",
                "6",
                "--out",
                str(out),
                "--csv-dir",
                str(csv_dir),
            ]
        )
        assert code == 0
        assert len(read_cases(out / "cases" / "5" / "cases.jsonl")) == 6
