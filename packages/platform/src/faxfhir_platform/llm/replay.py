"""Recording and replay of model calls (ADR 0005), so the CI eval gate needs no network.

A recording is keyed by what determines the answer: prompt id and version, the
output schema (name plus a hash of its JSON schema), the page image hashes and
the OCR text hash. The provider name is not in the key, so a recording made with
one provider replays under any configuration. Recordings hold synthetic data only.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

from faxfhir_core.providers import LLMProvider, LLMUsage, PageImage
from faxfhir_platform.llm.common import LLMError

RECORDING_FORMAT = 1


class ReplayMissError(LLMError):
    """No recording for this call. Re-record with a live provider."""


class RecordingStore(Protocol):
    def load(self, key: str) -> dict[str, Any] | None: ...

    def save(self, key: str, record: dict[str, Any]) -> None: ...


class DirectoryRecordingStore:
    """One pretty-printed JSON file per call: ``<dir>/<key[:2]>/<key>.json``."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, key: str) -> Path:
        return self._root / key[:2] / f"{key}.json"

    def load(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if not path.is_file():
            return None
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def save(self, key: str, record: dict[str, Any]) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def schema_fingerprint(schema: type[BaseModel]) -> str:
    body = json.dumps(schema.model_json_schema(), sort_keys=True, separators=(",", ":"))
    return f"{schema.__name__}:{hashlib.sha256(body.encode()).hexdigest()[:16]}"


def recording_key(
    *,
    prompt_id: str,
    prompt_version: str,
    pages: Sequence[PageImage],
    ocr_text: str,
    output_schema: type[BaseModel],
) -> str:
    parts = {
        "prompt": f"{prompt_id}/{prompt_version}",
        "schema": schema_fingerprint(output_schema),
        "pages": [[p.page, hashlib.sha256(p.png).hexdigest()] for p in pages],
        "ocr": hashlib.sha256(ocr_text.encode("utf-8")).hexdigest(),
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def _usage_to_dict(u: LLMUsage) -> dict[str, Any]:
    return {
        "model": u.model,
        "input_tokens": u.input_tokens,
        "output_tokens": u.output_tokens,
        "cost_usd": u.cost_usd,
        "latency_ms": u.latency_ms,
    }


class RecordingProvider:
    """Calls the live provider and saves every answer. Itself an ``LLMProvider``."""

    def __init__(self, inner: LLMProvider, store: RecordingStore) -> None:
        self._inner = inner
        self._store = store
        self.name = inner.name

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        result, usage = self._inner.extract(
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            pages=pages,
            ocr_text=ocr_text,
            output_schema=output_schema,
        )
        key = recording_key(
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            pages=pages,
            ocr_text=ocr_text,
            output_schema=output_schema,
        )
        self._store.save(
            key,
            {
                "format": RECORDING_FORMAT,
                "provider": self._inner.name,
                "prompt": f"{prompt_id}/{prompt_version}",
                "schema": schema_fingerprint(output_schema),
                "output": result.model_dump(mode="json"),
                "usage": _usage_to_dict(usage),
            },
        )
        return result, usage


class ReplayProvider:
    """Serves recorded answers; a miss raises :class:`ReplayMissError`. No network."""

    name = "replay"

    def __init__(self, store: RecordingStore) -> None:
        self._store = store

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        key = recording_key(
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            pages=pages,
            ocr_text=ocr_text,
            output_schema=output_schema,
        )
        record = self._store.load(key)
        if record is None or record.get("format") != RECORDING_FORMAT:
            raise ReplayMissError(f"no recording for {prompt_id}/{prompt_version} ({key[:12]})")
        u = record["usage"]
        usage = LLMUsage(
            model=str(u["model"]),
            input_tokens=int(u["input_tokens"]),
            output_tokens=int(u["output_tokens"]),
            cost_usd=float(u["cost_usd"]),
            latency_ms=int(u["latency_ms"]),
        )
        return output_schema.model_validate(record["output"]), usage
