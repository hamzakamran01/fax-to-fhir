"""Per-document eval recordings: everything the CI gate needs to replay one document.

A recording (``evals/recordings/<split>/<document_id>.json``) holds the ground
truth, the prepared pages' OCR and quality flags, the recorded wall times, and
every model answer. Replaying it re-runs the deterministic pipeline (packet
split, evidence checks, validators, matching, routing) with no document file,
no network and no platform-dependent image rendering.

Model answers are keyed by the document hash, prompt id and version, output
schema fingerprint, page numbers and OCR text hash. Page image bytes are not in
the key on purpose: replay has no images. Any prompt or schema change misses,
so the gate fails until the recordings are refreshed (and the eval delta is
recorded, as CLAUDE.md requires).

Recordings hold synthetic data only (Synthea patients, invented providers).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from faxfhir_core.providers import LLMProvider, LLMUsage, OCRPage, PageImage
from faxfhir_evals.ground_truth import DocumentTruth
from faxfhir_platform.llm.replay import RECORDING_FORMAT, ReplayMissError, schema_fingerprint
from faxfhir_platform.ocr.cache import page_from_json, page_to_json

BUNDLE_FORMAT = "1"


class RecordedPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_no: int = Field(ge=1)
    needs_refax: bool
    blank: bool = False
    prepare_ms: float
    ocr_ms: float
    ocr: dict[str, Any]
    """OCR page as stored by the OCR cache (words with boxes and confidences)."""

    def ocr_page(self) -> OCRPage:
        return page_from_json(json.dumps(self.ocr).encode(), page=self.page_no)

    @classmethod
    def from_ocr(
        cls, page: OCRPage, *, needs_refax: bool, blank: bool, prepare_ms: float, ocr_ms: float
    ) -> RecordedPage:
        return cls(
            page_no=page.page,
            needs_refax=needs_refax,
            blank=blank,
            prepare_ms=round(prepare_ms, 3),
            ocr_ms=round(ocr_ms, 3),
            ocr=json.loads(page_to_json(page)),
        )


class EvalRecording(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: str = BUNDLE_FORMAT
    document_id: str
    tier: str
    profile: str = ""
    document_sha256: str
    truth: DocumentTruth
    pages: list[RecordedPage] = Field(default_factory=list)
    calls: dict[str, dict[str, Any]] = Field(default_factory=dict)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        body = self.model_dump(mode="json")
        path.write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")

    def has_prompt(self, prompt_id: str) -> bool:
        """Was this prompt part of the recorded run? Optional steps replay only then."""
        return any(str(c["prompt"]).startswith(f"{prompt_id}/") for c in self.calls.values())

    @classmethod
    def load(cls, path: Path) -> EvalRecording:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))


def recording_path(root: Path, split: str, document_id: str) -> Path:
    return root / split / f"{document_id}.json"


def call_key(
    *,
    document_sha256: str,
    prompt_id: str,
    prompt_version: str,
    pages: Sequence[PageImage],
    ocr_text: str,
    output_schema: type[BaseModel],
) -> str:
    parts = {
        "document": document_sha256,
        "prompt": f"{prompt_id}/{prompt_version}",
        "schema": schema_fingerprint(output_schema),
        "pages": [p.page for p in pages],
        "ocr": hashlib.sha256(ocr_text.encode("utf-8")).hexdigest(),
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def _usage_from(record: dict[str, Any]) -> LLMUsage:
    u = record["usage"]
    return LLMUsage(
        model=str(u["model"]),
        input_tokens=int(u["input_tokens"]),
        output_tokens=int(u["output_tokens"]),
        cost_usd=float(u["cost_usd"]),
        latency_ms=int(u["latency_ms"]),
    )


class RecordingLLM:
    """Wraps a live provider and stores every answer in the recording."""

    def __init__(self, inner: LLMProvider, recording: EvalRecording) -> None:
        self._inner = inner
        self._recording = recording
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
        key = call_key(
            document_sha256=self._recording.document_sha256,
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            pages=pages,
            ocr_text=ocr_text,
            output_schema=output_schema,
        )
        self._recording.calls[key] = {
            "format": RECORDING_FORMAT,
            "provider": self._inner.name,
            "prompt": f"{prompt_id}/{prompt_version}",
            "schema": schema_fingerprint(output_schema),
            "output": result.model_dump(mode="json"),
            "usage": {
                "model": usage.model,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cost_usd": usage.cost_usd,
                "latency_ms": usage.latency_ms,
            },
        }
        return result, usage


class ReplayLLM:
    """Serves answers from a recording; a miss raises :class:`ReplayMissError`."""

    name = "replay"

    def __init__(self, recording: EvalRecording) -> None:
        self._recording = recording

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        key = call_key(
            document_sha256=self._recording.document_sha256,
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            pages=pages,
            ocr_text=ocr_text,
            output_schema=output_schema,
        )
        record = self._recording.calls.get(key)
        if record is None or record.get("format") != RECORDING_FORMAT:
            raise ReplayMissError(f"no recording for {prompt_id}/{prompt_version} ({key[:12]})")
        return output_schema.model_validate(record["output"]), _usage_from(record)
