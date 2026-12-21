"""Spend control for live eval runs: answer cache, hard budget, persistent OCR cache.

A live run costs money, so it must never pay twice for the same answer and must
stop at a limit the caller chose:

* :class:`MeteredLLM` reads through a directory of recorded answers. The key is
  the prompt, output schema, page image hashes and OCR text (see
  :func:`faxfhir_platform.llm.replay.recording_key`); the directory is per model
  and settings. Re-scoring or resuming a run is free, and only calls that failed
  or never ran are sent again.
* :class:`BudgetExceededError` stops new calls once the run has spent its budget.
  Calls already in flight finish, so the overshoot is at most one call per worker.
* :class:`DirectoryObjectStore` keeps OCR results between runs.

Nothing here sees or stores the API key; cached files hold synthetic data only.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel

from faxfhir_core.baseline import BASELINE_VERSION
from faxfhir_core.providers import LLMProvider, LLMUsage, PageImage
from faxfhir_platform.llm import LLMError, ReplayMissError, ReplayProvider
from faxfhir_platform.llm.replay import DirectoryRecordingStore, RecordingProvider
from faxfhir_platform.storage import ObjectNotFoundError

PRICES_PER_MTOK: Mapping[str, tuple[float, float]] = {
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-5.6-luna": (0.20, 1.20),
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6.2-sol": (2.00, 10.00),
}
"""USD per million input and output tokens: OpenAI standard list prices read on 2026-12-20
(https://developers.openai.com/api/docs/pricing). Cached-input discounts are ignored, so
reported cost is an upper bound."""

FAILED_CALL_USD = 0.002
"""Charged for a failed call until a dearer successful one has been seen."""
_SNAPSHOT = re.compile(r"-\d{4}-\d{2}-\d{2}$")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


class BudgetExceededError(LLMError):
    """The run reached its spending limit; no further model calls are made."""


def price_env(env: Mapping[str, str]) -> dict[str, str]:
    """``env`` with list prices filled in for a known OpenAI model.

    A live paid run with an unknown price would report cost 0 and defeat the
    budget, so it is refused.
    """
    merged = dict(env)
    provider = merged.get("FAXFHIR_LLM_PROVIDER", "").strip().lower()
    if provider not in ("openai", "bedrock"):
        return merged
    names = ("FAXFHIR_LLM_PRICE_INPUT_PER_MTOK", "FAXFHIR_LLM_PRICE_OUTPUT_PER_MTOK")
    given = [float(merged.get(name) or 0) > 0 for name in names]
    if all(given):
        return merged
    if any(given):
        raise ValueError(f"set both {names[0]} and {names[1]}, or neither")
    model = merged.get("FAXFHIR_OPENAI_MODEL", "") if provider == "openai" else "bedrock"
    price = PRICES_PER_MTOK.get(_SNAPSHOT.sub("", model))
    if price is None:
        raise ValueError(
            f"no list price for model '{model}': set FAXFHIR_LLM_PRICE_INPUT_PER_MTOK and "
            "FAXFHIR_LLM_PRICE_OUTPUT_PER_MTOK so the budget can be enforced"
        )
    merged["FAXFHIR_LLM_PRICE_INPUT_PER_MTOK"] = str(price[0])
    merged["FAXFHIR_LLM_PRICE_OUTPUT_PER_MTOK"] = str(price[1])
    return merged


def run_label(env: Mapping[str, str]) -> str:
    """Directory-safe name of the model and the settings that change its answers."""
    provider = env.get("FAXFHIR_LLM_PROVIDER", "").strip().lower() or "replay"
    if provider == "rules":
        return BASELINE_VERSION  # its answers change with its version, not with settings
    if provider != "openai":
        return provider
    parts = [
        env.get("FAXFHIR_OPENAI_MODEL", ""),
        f"effort-{env.get('FAXFHIR_OPENAI_REASONING_EFFORT') or 'default'}",
        f"detail-{env.get('FAXFHIR_OPENAI_IMAGE_DETAIL') or 'high'}",
    ]
    return _UNSAFE.sub("_", "_".join(parts))


class DirectoryObjectStore:
    """:class:`faxfhir_core.providers.ObjectStore` on local files (eval caches only)."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, key: str) -> Path:
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root.resolve()):
            raise ValueError("object key escapes the store")
        return path

    def put(self, *, key: str, data: bytes, content_type: str) -> None:
        del content_type
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write then rename: a killed run never leaves half a file behind.
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            handle.write(data)
        os.replace(handle.name, path)

    def get(self, *, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise ObjectNotFoundError(key)
        return path.read_bytes()

    def exists(self, *, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, *, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class MeteredLLM:
    """A live provider behind an answer cache and a spending limit. Thread-safe."""

    def __init__(self, inner: LLMProvider, *, cache_dir: Path, max_cost_usd: float) -> None:
        if max_cost_usd < 0:
            raise ValueError("the budget cannot be negative")
        store = DirectoryRecordingStore(cache_dir)
        self._cached = ReplayProvider(store)
        self._live = RecordingProvider(inner, store)
        self.name = inner.name
        self.max_cost_usd = max_cost_usd
        self._lock = threading.Lock()
        self.spent_usd = 0.0
        """New spending in this run. Cached answers keep their original cost in the report."""
        self.calls = 0
        self.cache_hits = 0
        self.errors = 0
        self._dearest_call = FAILED_CALL_USD

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        try:
            answer = self._cached.extract(
                prompt_id=prompt_id,
                prompt_version=prompt_version,
                pages=pages,
                ocr_text=ocr_text,
                output_schema=output_schema,
            )
        except ReplayMissError:
            pass
        else:
            with self._lock:
                self.cache_hits += 1
            return answer
        with self._lock:
            if self.spent_usd >= self.max_cost_usd:
                raise BudgetExceededError(f"budget of {self.max_cost_usd} USD reached")
            self.calls += 1
        try:
            result, usage = self._live.extract(
                prompt_id=prompt_id,
                prompt_version=prompt_version,
                pages=pages,
                ocr_text=ocr_text,
                output_schema=output_schema,
            )
        except LLMError as exc:
            with self._lock:
                self.errors += 1
                # A refused or unusable answer is billed, but its usage is lost with it.
                # Charge the dearest call seen, so the limit holds even when calls fail.
                self.spent_usd += self._dearest_call
            # LLMError messages carry a class and status only, never fax content.
            sys.stderr.write(f"[faxfhir-eval] {prompt_id}: {exc}\n")
            raise
        with self._lock:
            self.spent_usd += usage.cost_usd
            self._dearest_call = max(self._dearest_call, usage.cost_usd)
        return result, usage

    def summary(self) -> str:
        return (
            f"{self.calls} live calls, {self.cache_hits} cached answers, {self.errors} errors, "
            f"new spending {self.spent_usd:.4f} of {self.max_cost_usd:.2f} USD"
        )
