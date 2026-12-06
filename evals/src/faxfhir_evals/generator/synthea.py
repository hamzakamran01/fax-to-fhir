"""Synthea integration: run the generator jar, then load patients from its CSV export.

Synthea (https://github.com/synthetichealth/synthea) produces realistic but
entirely synthetic patients. It appends digits to names (``Wilfredo622``) to
mark them as synthetic; those are stripped here because real faxes never carry
them, and the evals should not get an easy tell.

The jar lives outside the repository (default ``D:/tools/synthea`` or the
``FAXFHIR_SYNTHEA_JAR`` variable); its output goes under the gitignored
``data/`` folder.
"""

from __future__ import annotations

import csv
import datetime as dt
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from faxfhir_core.reference.payers import Payer, normalize_payer
from faxfhir_core.schemas import Sex

DEFAULT_JAR = Path(
    os.environ.get("FAXFHIR_SYNTHEA_JAR", "D:/tools/synthea/synthea-with-dependencies.jar")
)
_DIGITS = re.compile(r"\d+")


@dataclass(frozen=True, slots=True)
class SyntheaPatient:
    id: str
    given_name: str
    middle_name: str | None
    family_name: str
    birth_date: dt.date
    sex: Sex
    address_line: str
    city: str
    state: str
    postal_code: str
    payer: Payer | None
    """Most recent payer, None if uninsured or unknown to the alias table."""

    def age_on(self, day: dt.date) -> int:
        years = day.year - self.birth_date.year
        return years - ((day.month, day.day) < (self.birth_date.month, self.birth_date.day))


def synthea_command(
    *, jar: Path, out_dir: Path, population: int, seed: int, state: str = "Massachusetts"
) -> list[str]:
    """Arguments for a reproducible run: fixed person seed and clinician seed, CSV only."""
    if population < 1:
        raise ValueError("population must be positive")
    return [
        "java",
        "-jar",
        str(jar),
        "-s",
        str(seed),
        "-cs",
        str(seed),
        "-p",
        str(population),
        "--exporter.baseDirectory",
        str(out_dir),
        "--exporter.csv.export",
        "true",
        "--exporter.fhir.export",
        "false",
        "--exporter.hospital.fhir.export",
        "false",
        "--exporter.practitioner.fhir.export",
        "false",
        state,
    ]


def run_synthea(*, jar: Path, out_dir: Path, population: int, seed: int) -> Path:
    """Run Synthea and return the CSV directory."""
    if not jar.exists():
        raise FileNotFoundError(f"Synthea jar not found at {jar} (set FAXFHIR_SYNTHEA_JAR)")
    out_dir.mkdir(parents=True, exist_ok=True)
    command = synthea_command(jar=jar, out_dir=out_dir, population=population, seed=seed)
    subprocess.run(command, check=True, capture_output=True, timeout=3600)  # noqa: S603
    return out_dir / "csv"


def clean_name(raw: str) -> str:
    """``Wilfredo622`` -> ``Wilfredo``; ``O'Kon112`` -> ``O'Kon``."""
    return _DIGITS.sub("", raw).strip()


def load_patients(csv_dir: Path) -> list[SyntheaPatient]:
    """Living patients with their latest payer. Order follows the CSV (deterministic)."""
    payer_names = _read_payers(csv_dir / "payers.csv")
    latest_payer = _latest_payers(csv_dir / "payer_transitions.csv")
    patients: list[SyntheaPatient] = []
    with (csv_dir / "patients.csv").open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["DEATHDATE"]:
                continue
            payer_name = payer_names.get(latest_payer.get(row["Id"], ""), "")
            middle = clean_name(row["MIDDLE"]) or None
            patients.append(
                SyntheaPatient(
                    id=row["Id"],
                    given_name=clean_name(row["FIRST"]),
                    middle_name=middle,
                    family_name=clean_name(row["LAST"]),
                    birth_date=dt.date.fromisoformat(row["BIRTHDATE"]),
                    sex=Sex.MALE if row["GENDER"] == "M" else Sex.FEMALE,
                    address_line=row["ADDRESS"],
                    city=row["CITY"],
                    state=_state_code(row["STATE"]),
                    postal_code=_zip(row["ZIP"]),
                    payer=normalize_payer(payer_name) if payer_name else None,
                )
            )
    return patients


def _read_payers(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["Id"]: row["NAME"] for row in csv.DictReader(handle)}


def _latest_payers(path: Path) -> dict[str, str]:
    latest: dict[str, tuple[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            current = latest.get(row["PATIENT"])
            if current is None or row["START_DATE"] > current[0]:
                latest[row["PATIENT"]] = (row["START_DATE"], row["PAYER"])
    return {patient: payer for patient, (_start, payer) in latest.items()}


_STATE_CODES = {"Massachusetts": "MA"}


def _state_code(name: str) -> str:
    return _STATE_CODES.get(name, name[:2].upper())


def _zip(raw: str) -> str:
    """Synthea leaves some ZIPs as ``00000``; keep five digits, pad short ones."""
    digits = re.sub(r"\D", "", raw)[:5]
    return digits.zfill(5) if digits else "00000"
