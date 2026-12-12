"""FHIR server adapters: Medplum (primary) and HAPI FHIR (second target, ADR 0020).

``FAXFHIR_FHIR_TARGET`` picks the server the worker searches and writes to:
``medplum`` (default) or ``hapi``. Staff sign-in stays on Medplum either way.
"""

from __future__ import annotations

from collections.abc import Mapping

from faxfhir_platform.fhir.hapi import HapiClient, HapiSettings, build_hapi_client
from faxfhir_platform.fhir.http import (
    FHIRAuthError,
    FHIRError,
    FHIRHttpClient,
    FHIRUnavailableError,
    SearchPage,
)
from faxfhir_platform.fhir.medplum import MedplumClient, MedplumSettings, build_medplum_client

FHIR_TARGETS = ("medplum", "hapi")


def build_fhir_adapter(env: Mapping[str, str]) -> FHIRHttpClient | None:
    """The configured FHIR target, or None when it has no settings.

    Raises ``ValueError`` for an unknown ``FAXFHIR_FHIR_TARGET``: a typo must not
    silently send writes to the wrong server.
    """
    target = env.get("FAXFHIR_FHIR_TARGET", "medplum").strip().lower() or "medplum"
    if target == "medplum":
        return build_medplum_client(env)
    if target == "hapi":
        return build_hapi_client(env)
    raise ValueError(f"FAXFHIR_FHIR_TARGET must be one of {', '.join(FHIR_TARGETS)}")


__all__ = [
    "FHIR_TARGETS",
    "FHIRAuthError",
    "FHIRError",
    "FHIRHttpClient",
    "FHIRUnavailableError",
    "HapiClient",
    "HapiSettings",
    "MedplumClient",
    "MedplumSettings",
    "SearchPage",
    "build_fhir_adapter",
    "build_hapi_client",
    "build_medplum_client",
]
