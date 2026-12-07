"""FHIR server adapters (Medplum today, HAPI FHIR later: PLAN.md 5.1)."""

from faxfhir_platform.fhir.medplum import (
    FHIRAuthError,
    FHIRError,
    FHIRUnavailableError,
    MedplumClient,
    MedplumSettings,
    SearchPage,
    build_fhir_adapter,
)

__all__ = [
    "FHIRAuthError",
    "FHIRError",
    "FHIRUnavailableError",
    "MedplumClient",
    "MedplumSettings",
    "SearchPage",
    "build_fhir_adapter",
]
