"""In-memory FHIR adapter for worker tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from faxfhir_core.providers import FHIRWriteResult
from faxfhir_platform.fhir import FHIRUnavailableError


class FakeFHIR:
    name = "fake"

    def __init__(self, resources: Sequence[dict[str, Any]] = (), *, fail: bool = False) -> None:
        self.resources = list(resources)
        self.fail = fail
        self.queries: list[dict[str, str]] = []

    def search(self, resource_type: str, params: Mapping[str, str]) -> Sequence[dict[str, Any]]:
        if self.fail:
            raise ConnectionError("FHIR server down")
        self.queries.append(dict(params))
        return list(self.resources)

    def transact(self, *, bundle: dict[str, Any], idempotency_key: str) -> FHIRWriteResult:
        raise NotImplementedError


def patient(fhir_id: str, given: str, family: str, birth_date: str | None = None) -> dict[str, Any]:
    resource: dict[str, Any] = {
        "resourceType": "Patient",
        "id": fhir_id,
        "name": [{"use": "official", "given": [given], "family": family}],
    }
    if birth_date:
        resource["birthDate"] = birth_date
    return resource


class ConditionalFHIR:
    """Conditional create semantics: one resource per ifNoneExist, replays return it."""

    name = "fake-fhir"

    def __init__(self) -> None:
        self.by_condition: dict[str, str] = {}
        self.transactions = 0
        self.last_bundle: dict[str, Any] | None = None
        self.fail_next: list[Exception] = []
        self.lose_response_once = False

    def transact(self, *, bundle: dict[str, Any], idempotency_key: str) -> FHIRWriteResult:
        if self.fail_next:
            raise self.fail_next.pop(0)
        self.transactions += 1
        self.last_bundle = bundle
        ids: dict[str, str] = {}
        created = 0
        for entry in bundle["entry"]:
            resource = entry["resource"]["resourceType"]
            condition = f"{resource}?{entry['request']['ifNoneExist']}"
            if condition not in self.by_condition:
                self.by_condition[condition] = f"{resource}/{len(self.by_condition) + 1}"
                created += 1
            ids[entry["fullUrl"]] = self.by_condition[condition]
        if self.lose_response_once:
            self.lose_response_once = False
            raise FHIRUnavailableError("ReadTimeout")  # committed, but the reply was lost
        return FHIRWriteResult(
            idempotency_key=idempotency_key,
            resource_ids=ids,
            created=created > 0,
            created_count=created,
            existing_count=len(ids) - created,
        )

    def count(self, resource_type: str) -> int:
        return sum(1 for c in self.by_condition if c.startswith(f"{resource_type}?"))
