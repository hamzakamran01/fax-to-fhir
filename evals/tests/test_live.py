"""Spend control: cached answers are free, the budget is hard, unknown prices are refused."""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pydantic import BaseModel

from faxfhir_core.baseline import BASELINE_VERSION
from faxfhir_core.providers import LLMUsage, PageImage
from faxfhir_evals.live import (
    BudgetExceededError,
    DirectoryObjectStore,
    MeteredLLM,
    price_env,
    run_label,
)
from faxfhir_platform.llm import LLMError
from faxfhir_platform.storage import ObjectNotFoundError


class Answer(BaseModel):
    text: str


class PaidLLM:
    name = "paid"

    def __init__(self, cost: float = 0.4, fail: bool = False) -> None:
        self.cost, self.fail, self.calls = cost, fail, 0

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        self.calls += 1
        if self.fail:
            raise LLMError("OpenAI call failed (RateLimitError, 429)")
        return output_schema.model_validate({"text": ocr_text}), LLMUsage(
            "paid-1", 10, 5, self.cost, 900
        )


def ask(llm: MeteredLLM, text: str) -> LLMUsage:
    answer, usage = llm.extract(
        prompt_id="p",
        prompt_version="v1",
        pages=[PageImage(1, b"png")],
        ocr_text=text,
        output_schema=Answer,
    )
    assert answer.text == text
    return usage


def test_a_repeated_question_is_free_across_runs(tmp_path: Path) -> None:
    inner = PaidLLM()
    first = MeteredLLM(inner, cache_dir=tmp_path, max_cost_usd=1)
    ask(first, "a")
    resumed = MeteredLLM(inner, cache_dir=tmp_path, max_cost_usd=0)  # no money left at all
    usage = ask(resumed, "a")
    assert inner.calls == 1
    assert resumed.spent_usd == 0.0
    assert usage.cost_usd == 0.4  # the report still shows what the answer cost
    assert usage.latency_ms == 900


def test_budget_stops_new_calls(tmp_path: Path) -> None:
    inner = PaidLLM(cost=0.4)
    llm = MeteredLLM(inner, cache_dir=tmp_path, max_cost_usd=0.75)
    ask(llm, "a")
    ask(llm, "b")  # 0.4 spent is under the limit, so this one runs
    with pytest.raises(BudgetExceededError):
        ask(llm, "c")
    assert inner.calls == 2
    assert ask(llm, "a").cost_usd == 0.4  # cached answers still work


def test_budget_overshoot_is_at_most_one_call_per_worker(tmp_path: Path) -> None:
    inner = PaidLLM(cost=1.0)
    llm = MeteredLLM(inner, cache_dir=tmp_path, max_cost_usd=2)

    def attempt(n: int) -> bool:
        try:
            ask(llm, str(n))
        except BudgetExceededError:
            return False
        return True

    with ThreadPoolExecutor(4) as pool:
        done = sum(pool.map(attempt, range(40)))
    assert 2 <= done <= 2 + 4


def test_failed_calls_are_not_cached(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    broken = MeteredLLM(PaidLLM(fail=True), cache_dir=tmp_path, max_cost_usd=1)
    with pytest.raises(LLMError):
        ask(broken, "a")
    assert "RateLimitError, 429" in capsys.readouterr().err
    healthy = PaidLLM()
    ask(MeteredLLM(healthy, cache_dir=tmp_path, max_cost_usd=1), "a")
    assert healthy.calls == 1


def test_prices_are_known_or_the_run_is_refused() -> None:
    env = {"FAXFHIR_LLM_PROVIDER": "openai", "FAXFHIR_OPENAI_MODEL": "gpt-5.4-mini-2026-03-17"}
    assert price_env(env)["FAXFHIR_LLM_PRICE_OUTPUT_PER_MTOK"] == "4.5"
    with pytest.raises(ValueError, match="no list price"):
        price_env({**env, "FAXFHIR_OPENAI_MODEL": "mystery"})
    explicit = {
        **env,
        "FAXFHIR_OPENAI_MODEL": "mystery",
        "FAXFHIR_LLM_PRICE_INPUT_PER_MTOK": "3",
        "FAXFHIR_LLM_PRICE_OUTPUT_PER_MTOK": "9",
    }
    assert price_env(explicit) == explicit
    assert price_env({"FAXFHIR_LLM_PROVIDER": "rules"}) == {"FAXFHIR_LLM_PROVIDER": "rules"}


def test_half_a_price_and_unpriced_bedrock_are_refused() -> None:
    openai = {"FAXFHIR_LLM_PROVIDER": "openai", "FAXFHIR_OPENAI_MODEL": "gpt-6-luna"}
    with pytest.raises(ValueError, match="or neither"):
        price_env(openai | {"FAXFHIR_LLM_PRICE_INPUT_PER_MTOK": "1"})
    with pytest.raises(ValueError, match="no list price"):
        price_env({"FAXFHIR_LLM_PROVIDER": "bedrock"})


def test_failed_calls_count_against_the_budget(tmp_path: Path) -> None:
    inner = PaidLLM(cost=0.4)
    llm = MeteredLLM(inner, cache_dir=tmp_path, max_cost_usd=0.7)
    ask(llm, "one")
    inner.fail = True
    with pytest.raises(LLMError):
        ask(llm, "two")
    assert llm.spent_usd == pytest.approx(0.8)  # the failed call may have been billed
    with pytest.raises(BudgetExceededError):
        ask(llm, "three")


def test_run_label_separates_settings_and_never_holds_the_key() -> None:
    env = {
        "FAXFHIR_LLM_PROVIDER": "openai",
        "FAXFHIR_OPENAI_MODEL": "gpt-6-luna",
        "OPENAI_API_KEY": "not-a-real-key",
    }
    assert run_label(env) == "gpt-6-luna_effort-default_detail-high"
    low = run_label({**env, "FAXFHIR_OPENAI_REASONING_EFFORT": "low"})
    assert low == "gpt-6-luna_effort-low_detail-high"
    assert "not-a-real-key" not in low
    assert run_label({"FAXFHIR_LLM_PROVIDER": "rules"}) == BASELINE_VERSION


def test_directory_store_round_trip_and_containment(tmp_path: Path) -> None:
    store = DirectoryObjectStore(tmp_path / "root")
    store.put(key="a/b.json", data=b"1", content_type="application/json")
    assert store.exists(key="a/b.json")
    assert store.get(key="a/b.json") == b"1"
    with pytest.raises(ObjectNotFoundError):
        store.get(key="missing")
    with pytest.raises(ValueError, match="escapes"):
        store.put(key="../outside", data=b"", content_type="text/plain")
