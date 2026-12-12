"""FHIR server adapters on a shared REST client (Medplum today, HAPI FHIR next: PLAN 5.1)."""

from __future__ import annotations

from collections.abc import Mapping

from faxfhir_platform.fhir.http import (
    FHIRAuthError,
    FHIRError,
    FHIRHttpClient,
    FHIRUnavailableError,
    SearchPage,
)
from faxfhir_platform.fhir.medplum import MedplumClient, MedplumSettings, build_medplum_client

FHIR_TARGETS = ("medplum",)


def build_fhir_adapter(env: Mapping[str, str]) -> FHIRHttpClient | None:
    """The configured FHIR target, or None when it has no settings.

    Raises ``ValueError`` for an unknown ``FAXFHIR_FHIR_TARGET``: a typo must not
    silently send writes to the wrong server.
    """
    target = env.get("FAXFHIR_FHIR_TARGET", "medplum").strip().lower() or "medplum"
    if target == "medplum":
        return build_medplum_client(env)
    raise ValueError(f"FAXFHIR_FHIR_TARGET must be one of {', '.join(FHIR_TARGETS)}")


__all__ = [
    "FHIR_TARGETS",
    "FHIRAuthError",
    "FHIRError",
    "FHIRHttpClient",
    "FHIRUnavailableError",
    "MedplumClient",
    "MedplumSettings",
    "SearchPage",
    "build_fhir_adapter",
    "build_medplum_client",
]
