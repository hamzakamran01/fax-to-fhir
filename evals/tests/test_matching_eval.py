from __future__ import annotations

import datetime as dt
import random

from faxfhir_core.matching import Candidate, PatientFacts, Thresholds
from faxfhir_evals.matching_eval import (
    blocking_candidates,
    evaluate,
    lookalike,
    misread_id,
    noisy_copy,
    ocr_typo,
    twin,
)

GIVEN = ["Aurelia", "Tobin", "Imani", "Corwin", "Delphine", "Ezra", "Marisol", "Henrik"]
FAMILY = ["Quillfeather", "Marlow", "Brightwater", "Ashdown", "Fenwick", "Larkspur", "Vane", "Holt"]


def people(n: int = 60, seed: int = 9) -> list[PatientFacts]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        out.append(
            PatientFacts(
                given_name=rng.choice(GIVEN),
                family_name=f"{rng.choice(FAMILY)}{'son' * (i % 3)}",
                birth_date=dt.date(rng.randint(1940, 2015), rng.randint(1, 12), rng.randint(1, 28)),
                sex=rng.choice(["female", "male"]),
                phone_e164=f"+1617555{rng.randrange(100, 199):04d}",
                postal_code=f"0{rng.randrange(1001, 2791):04d}",
                member_id=f"W{rng.randrange(10**8, 10**9)}",
            )
        )
    return out


def test_ocr_typo_changes_at_most_one_character() -> None:
    rng = random.Random(1)
    for _ in range(50):
        typo = ocr_typo(rng, "Quillfeather")
        assert abs(len(typo) - len("Quillfeather")) <= 1
    assert ocr_typo(rng, "Xyz") == "Xyz"


def test_noisy_copy_and_lookalike_shapes() -> None:
    rng = random.Random(2)
    person = people(1)[0]
    noisy = noisy_copy(rng, person)
    assert noisy.birth_date is not None
    other = lookalike(rng, person, people(5))
    assert other.birth_date != person.birth_date


def test_a_twin_differs_only_in_given_name_and_one_id_character() -> None:
    rng = random.Random(5)
    person = people(1)[0]
    other = twin(rng, person, people(20))
    assert other.given_name != person.given_name
    assert (other.family_name, other.birth_date) == (person.family_name, person.birth_date)
    assert person.member_id is not None
    assert other.member_id is not None
    assert sum(a != b for a, b in zip(person.member_id, other.member_id, strict=True)) == 1


def test_a_misread_id_keeps_its_shape() -> None:
    rng = random.Random(6)
    for _ in range(50):
        read = misread_id(rng, "9AA9AA9AA99")
        assert read != "9AA9AA9AA99"
        assert [c.isdigit() for c in read] == [c.isdigit() for c in "9AA9AA9AA99"]


def test_blocking_finds_the_true_patient() -> None:
    crowd = people()
    ehr = [Candidate(fhir_id=str(i), facts=p) for i, p in enumerate(crowd)]
    found = blocking_candidates(crowd[7], ehr)
    assert "7" in {c.fhir_id for c in found}


def test_evaluate_meets_precision_target_on_synthetic_people() -> None:
    metrics = evaluate(people(), seed=3)
    assert metrics.queries == 132  # 60 patients, 60 lookalikes, 12 twins
    assert metrics.precision >= 0.98
    assert metrics.recall > 0.8
    assert metrics.correct_existing + metrics.wrong_existing == metrics.existing_decisions


def test_stricter_threshold_never_raises_wrong_links() -> None:
    loose = evaluate(people(), seed=4, thresholds=Thresholds(existing=0.8, possible=0.7))
    strict = evaluate(people(), seed=4, thresholds=Thresholds(existing=0.97, possible=0.7))
    assert strict.wrong_existing <= loose.wrong_existing
    assert strict.existing_decisions <= loose.existing_decisions
