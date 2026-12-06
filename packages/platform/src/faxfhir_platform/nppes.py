"""NPPES NPI Registry lookup (PRD F5): is this NPI real, and does the name match?

* :class:`StubNppes` serves records from a JSON file (the generator writes
  ``nppes_stub.json``). Evals and CI always use it: synthetic NPIs must never
  be resolved against the live registry (docs/EVALS.md).
* :class:`HttpNppes` calls the public CMS API (no key) with a small in-process
  TTL cache. Only an NPI goes out; no patient data is ever sent.

:func:`check_npi_registry` combines a lookup with the referrer name on the fax.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from faxfhir_core.validators.agreement import normalize
from faxfhir_core.validators.base import Check, Status, missing, ok

NPPES_URL = "https://npiregistry.cms.hhs.gov/api/"


@dataclass(frozen=True, slots=True)
class NpiRecord:
    npi: str
    first_name: str
    last_name: str
    organization_name: str
    enumeration_type: str
    """``NPI-1`` individual, ``NPI-2`` organization."""


class NppesLookup(Protocol):
    def lookup(self, npi: str) -> NpiRecord | None:
        """Return the registry record, or None if the NPI is not registered."""
        ...


def _record(raw: Mapping[str, str]) -> NpiRecord:
    return NpiRecord(
        npi=raw.get("npi", ""),
        first_name=raw.get("first_name", ""),
        last_name=raw.get("last_name", ""),
        organization_name=raw.get("organization_name", ""),
        enumeration_type=raw.get("enumeration_type", ""),
    )


class StubNppes:
    def __init__(self, records: Mapping[str, Mapping[str, str]]) -> None:
        self._records = {npi: _record(raw) for npi, raw in records.items()}

    @classmethod
    def from_file(cls, path: Path) -> StubNppes:
        data: dict[str, dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
        return cls(data)

    def lookup(self, npi: str) -> NpiRecord | None:
        return self._records.get(npi)


class NppesUnavailableError(RuntimeError):
    """The registry could not be reached; the caller marks the check NOT_CHECKED."""


class HttpNppes:
    def __init__(
        self,
        *,
        base_url: str = NPPES_URL,
        timeout: float = 5.0,
        ttl_seconds: float = 24 * 3600,
        max_entries: int = 10_000,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self.ttl = ttl_seconds
        self.max_entries = max_entries
        self._cache: OrderedDict[str, tuple[float, NpiRecord | None]] = OrderedDict()

    def lookup(self, npi: str) -> NpiRecord | None:
        now = time.monotonic()
        cached = self._cache.get(npi)
        if cached is not None and now - cached[0] < self.ttl:
            self._cache.move_to_end(npi)
            return cached[1]
        record = self._fetch(npi)
        self._cache[npi] = (now, record)
        self._cache.move_to_end(npi)
        while len(self._cache) > self.max_entries:
            self._cache.popitem(last=False)
        return record

    def _fetch(self, npi: str) -> NpiRecord | None:
        query = urllib.parse.urlencode({"version": "2.1", "number": npi})
        if not _allowed_url(self.base_url):
            raise ValueError("NPPES base URL must be https (plain http only on loopback)")
        try:
            with urllib.request.urlopen(  # noqa: S310  (scheme checked by _allowed_url)
                f"{self.base_url}?{query}", timeout=self.timeout
            ) as response:
                body = json.loads(response.read().decode())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            raise NppesUnavailableError from None
        results = body.get("results") or []
        if not results:
            return None
        first = results[0]
        basic = first.get("basic", {})
        return NpiRecord(
            npi=str(first.get("number", npi)),
            first_name=basic.get("first_name", ""),
            last_name=basic.get("last_name", ""),
            organization_name=basic.get("organization_name", ""),
            enumeration_type=first.get("enumeration_type", ""),
        )


def _allowed_url(url: str) -> bool:
    if url.startswith("https://"):
        return True
    host = urllib.parse.urlsplit(url).hostname
    return url.startswith("http://") and host in {"127.0.0.1", "localhost", "::1"}


def check_npi_registry(npi: str | None, referrer_name: str | None, lookup: NppesLookup) -> Check:
    """Registered NPI whose registry last name (or organization) appears in the fax name."""
    if not npi:
        return missing()
    try:
        record = lookup.lookup(npi)
    except NppesUnavailableError:
        return Check(Status.NOT_CHECKED, "registry_unavailable")
    if record is None:
        return Check(Status.INVALID, "not_registered")
    if not referrer_name:
        return ok("registered_name_unchecked", npi)
    name = normalize(referrer_name)
    expected = record.last_name or record.organization_name
    if expected and normalize(expected) in name:
        return ok(normalized=npi)
    return Check(Status.WARNING, "name_mismatch", npi)
