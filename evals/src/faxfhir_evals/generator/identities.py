"""Synthetic identities that are not in Synthea: referring providers, phones, member ids.

Every value is derived from a seeded :class:`random.Random`, so a dataset is
reproducible from its seed.

* **NPIs** are random 9-digit bodies starting with 1 plus a correct check digit.
  A synthetic NPI can coincide with a real one by chance, so evals never call
  the live NPPES registry: they use the recorded stub built from
  :func:`nppes_stub_records` (docs/EVALS.md).
* **Phone and fax numbers** use the 555-0100 to 555-0199 block, which the North
  American Numbering Plan reserves for fictional use.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from faxfhir_core.reference.payers import Payer
from faxfhir_core.validators.npi import npi_check_digit

AREA_CODES = ("617", "508", "781", "978", "413", "774", "339", "351")

GIVEN_NAMES = (
    "Amara", "Benjamin", "Chen", "Daniela", "Elijah", "Farah", "Gabriel", "Hana", "Isaac",
    "Jasmine", "Kofi", "Leila", "Mateo", "Nadia", "Omar", "Priya", "Quentin", "Rosa",
    "Samuel", "Tanvi", "Usman", "Valeria", "Wei", "Ximena", "Yusuf", "Zoe",
)  # fmt: skip
FAMILY_NAMES = (
    "Abernathy", "Bhatt", "Castellano", "Delacroix", "Eriksen", "Fairbanks", "Goldberg",
    "Haddad", "Iwasaki", "Jablonski", "Kowalczyk", "Lindqvist", "Mbeki", "Nakamura",
    "Okafor", "Petrov", "Quintero", "Rasmussen", "Sorensen", "Thibodeaux", "Umarov",
    "Vasquez", "Whitfield", "Xiong", "Yamamoto", "Zielinski",
)  # fmt: skip
PRACTICE_PREFIXES = (
    "Riverside", "Harborview", "Maple Street", "North Shore", "Pioneer Valley", "Cedar Hill",
    "Lakeside", "Summit", "Bayside", "Old Colony", "Greenfield", "Kingsbury",
)  # fmt: skip
PRACTICE_SUFFIXES = (
    "Family Medicine", "Primary Care", "Internal Medicine Associates", "Pediatrics",
    "Community Health Center", "Medical Group", "Health Partners",
)  # fmt: skip
CREDENTIALS = ("MD", "DO", "NP", "PA-C")


def synthetic_npi(rng: random.Random) -> str:
    body = "1" + "".join(str(rng.randrange(10)) for _ in range(8))
    return body + str(npi_check_digit(body))


def fictional_phone(rng: random.Random) -> str:
    """E.164-free display form, as printed on faxes: ``(617) 555-0142``."""
    return f"({rng.choice(AREA_CODES)}) 555-01{rng.randrange(100):02d}"


def member_id(rng: random.Random, payer: Payer) -> str:
    out = []
    for rule in payer.member_id_pattern:
        if rule == "A":
            out.append(chr(ord("A") + rng.randrange(26)))
        elif rule == "9":
            out.append(str(rng.randrange(10)))
        else:
            out.append(rule)
    return "".join(out)


def group_number(rng: random.Random) -> str:
    return f"{rng.randrange(10_000, 99_999)}-{rng.randrange(100, 999)}"


@dataclass(frozen=True, slots=True)
class Provider:
    given_name: str
    family_name: str
    credential: str
    npi: str
    practice: str
    phone: str
    fax: str

    @property
    def display_name(self) -> str:
        return f"{self.given_name} {self.family_name}, {self.credential}"


def make_providers(rng: random.Random, count: int) -> list[Provider]:
    """A pool of referring providers with unique NPIs."""
    providers: list[Provider] = []
    seen: set[str] = set()
    while len(providers) < count:
        npi = synthetic_npi(rng)
        if npi in seen:
            continue
        seen.add(npi)
        practice = f"{rng.choice(PRACTICE_PREFIXES)} {rng.choice(PRACTICE_SUFFIXES)}"
        providers.append(
            Provider(
                given_name=rng.choice(GIVEN_NAMES),
                family_name=rng.choice(FAMILY_NAMES),
                credential=rng.choice(CREDENTIALS),
                npi=npi,
                practice=practice,
                phone=fictional_phone(rng),
                fax=fictional_phone(rng),
            )
        )
    return providers


def nppes_stub_records(providers: list[Provider]) -> dict[str, dict[str, str]]:
    """NPI -> minimal registry record, the shape the NPPES stub serves in evals and CI."""
    return {
        p.npi: {
            "npi": p.npi,
            "first_name": p.given_name.upper(),
            "last_name": p.family_name.upper(),
            "credential": p.credential,
            "enumeration_type": "NPI-1",
        }
        for p in providers
    }
