"""Reference data for the validate stage, configured by environment.

* ``FAXFHIR_ICD10_ORDER_FILE``: path to the CDC/NCHS ``icd10cm_order_<year>.txt``
  (``just icd10-download`` fetches it into ``data/reference/``). Unset: ICD-10-CM
  codes are shape-checked only (``not_checked``).
* ``FAXFHIR_NPPES``: ``stub`` (with ``FAXFHIR_NPPES_STUB_FILE``), ``http`` (the
  public CMS registry, NPI only, no patient data) or unset (registry not checked).
  Evals and CI always use ``stub``: synthetic NPIs never go to the live registry.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from faxfhir_core.validation import NpiRegistryCheck
from faxfhir_core.validators.base import Check
from faxfhir_core.validators.fields import load_icd10_order_file
from faxfhir_platform.nppes import HttpNppes, NppesLookup, StubNppes, check_npi_registry


def load_icd10_codes(env: Mapping[str, str]) -> frozenset[str] | None:
    path = env.get("FAXFHIR_ICD10_ORDER_FILE", "").strip()
    if not path:
        return None
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    codes = load_icd10_order_file(lines)
    if not codes:
        raise ValueError("FAXFHIR_ICD10_ORDER_FILE has no billable codes")
    return codes


def build_npi_registry(env: Mapping[str, str]) -> NpiRegistryCheck | None:
    mode = env.get("FAXFHIR_NPPES", "").strip().lower()
    lookup: NppesLookup
    if not mode:
        return None
    if mode == "stub":
        stub_file = env.get("FAXFHIR_NPPES_STUB_FILE", "").strip()
        if not stub_file:
            raise ValueError("FAXFHIR_NPPES=stub needs FAXFHIR_NPPES_STUB_FILE")
        lookup = StubNppes.from_file(Path(stub_file))
    elif mode == "http":
        lookup = HttpNppes()
    else:
        raise ValueError("FAXFHIR_NPPES must be stub, http or empty")

    def check(npi: str, referrer_name: str | None) -> Check:
        return check_npi_registry(npi, referrer_name, lookup)

    return check
