"""LLM adapters, replay and factory. No network: OpenAI runs through an httpx mock
transport (the real SDK parse path), Bedrock through botocore's Stubber.
All content is synthetic."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import boto3
import httpx
import pytest
from botocore.stub import ANY, Stubber
from openai import OpenAI
from pydantic import BaseModel, ConfigDict

from faxfhir_core.prompts import PromptNotFoundError, load_prompt
from faxfhir_core.providers import LLMProvider, LLMUsage, PageImage
from faxfhir_platform.llm import (
    BedrockProvider,
    DirectoryRecordingStore,
    LLMError,
    LLMOutputError,
    LLMRefusalError,
    OpenAIProvider,
    Pricing,
    RecordingProvider,
    ReplayMissError,
    ReplayProvider,
    build_llm_provider,
    second_read_enabled,
)
from faxfhir_platform.llm.common import UNTRUSTED_NOTICE, parse_json_output, user_text
from faxfhir_platform.llm.replay import recording_key


class PageLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_type: str
    confidence: float


PAGES = [PageImage(page=1, png=b"\x89PNG page one"), PageImage(page=2, png=b"\x89PNG page two")]
OCR = "REFERRAL ORDER\nPatient: TESTPATIENT, ALEX"


def fake_prompt(prompt_id: str, version: str) -> str:
    return f"PROMPT {prompt_id} {version}"


# ------------------------------------------------------------------ common


def test_parse_json_output_accepts_fenced_and_rejects_invalid() -> None:
    assert parse_json_output('```json\n{"doc_type":"referral","confidence":0.9}\n```', PageLabel)
    with pytest.raises(LLMOutputError) as err:
        parse_json_output('{"doc_type": "referral", "secret": "TESTPATIENT"}', PageLabel)
    assert "TESTPATIENT" not in str(err.value)


def test_pricing() -> None:
    assert Pricing(2.0, 8.0).cost(1_000_000, 500_000) == 6.0
    assert Pricing().cost(10, 10) == 0.0


def test_prompt_registry_validates_names() -> None:
    with pytest.raises(ValueError, match="snake_case"):
        load_prompt("../etc", "v1")
    with pytest.raises(PromptNotFoundError):
        load_prompt("no_such_prompt", "v1")


# ------------------------------------------------------------------ openai


def _openai_client(handler: Any) -> OpenAI:
    return OpenAI(
        api_key="test-key",
        base_url="https://openai.test/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )


def _completion(content: str | None, refusal: str | None = None) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": "test-vision-model",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": content, "refusal": refusal},
            }
        ],
        "usage": {"prompt_tokens": 1200, "completion_tokens": 80, "total_tokens": 1280},
    }


def test_openai_structured_output_round_trip() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json=_completion('{"doc_type":"referral","confidence":0.97}'))

    provider = OpenAIProvider(
        model="test-vision-model",
        client=_openai_client(handler),
        pricing=Pricing(1.0, 4.0),
        prompt_loader=fake_prompt,
    )
    assert isinstance(provider, LLMProvider)
    result, usage = provider.extract(
        prompt_id="classify_page",
        prompt_version="v1",
        pages=PAGES,
        ocr_text=OCR,
        output_schema=PageLabel,
    )
    assert result == PageLabel(doc_type="referral", confidence=0.97)
    assert (usage.input_tokens, usage.output_tokens) == (1200, 80)
    assert usage.cost_usd == round((1200 * 1.0 + 80 * 4.0) / 1e6, 6)

    assert seen["response_format"]["type"] == "json_schema"
    assert seen["response_format"]["json_schema"]["strict"] is True
    assert "tools" not in seen
    system, user = seen["messages"]
    assert system["content"].startswith("PROMPT classify_page v1")
    assert UNTRUSTED_NOTICE in system["content"]
    assert "<ocr_text>" in user["content"][0]["text"]
    assert [c["type"] for c in user["content"]] == ["text", "image_url", "image_url"]


def test_openai_refusal_and_http_errors_are_clean() -> None:
    refusing = OpenAIProvider(
        model="m",
        client=_openai_client(lambda r: httpx.Response(200, json=_completion(None, "no"))),
        prompt_loader=fake_prompt,
    )
    with pytest.raises(LLMRefusalError):
        refusing.extract(
            prompt_id="p", prompt_version="v1", pages=[], ocr_text=OCR, output_schema=PageLabel
        )

    failing = OpenAIProvider(
        model="m",
        client=_openai_client(lambda r: httpx.Response(500, json={"error": {"message": OCR}})),
        prompt_loader=fake_prompt,
    )
    with pytest.raises(LLMError) as err:
        failing.extract(
            prompt_id="p", prompt_version="v1", pages=[], ocr_text=OCR, output_schema=PageLabel
        )
    assert "TESTPATIENT" not in str(err.value)


# ------------------------------------------------------------------ bedrock


def _converse_reply(text: str, stop: str = "end_turn") -> dict[str, Any]:
    return {
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        "stopReason": stop,
        "usage": {"inputTokens": 900, "outputTokens": 40, "totalTokens": 940},
        "metrics": {"latencyMs": 10},
    }


def _bedrock() -> tuple[BedrockProvider, Stubber]:
    client = boto3.client(
        "bedrock-runtime", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x"
    )
    provider = BedrockProvider(
        model_id="test.claude-model", client=client, prompt_loader=fake_prompt
    )
    return provider, Stubber(client)


EXPECTED = {"modelId": "test.claude-model", "system": ANY, "messages": ANY, "inferenceConfig": ANY}


def test_bedrock_parses_json_reply() -> None:
    provider, stub = _bedrock()
    with stub:
        stub.add_response(
            "converse", _converse_reply('{"doc_type":"lab_result","confidence":0.8}'), EXPECTED
        )
        result, usage = provider.extract(
            prompt_id="classify_page",
            prompt_version="v1",
            pages=PAGES,
            ocr_text=OCR,
            output_schema=PageLabel,
        )
    assert result.doc_type == "lab_result"
    assert (usage.input_tokens, usage.output_tokens) == (900, 40)


def test_bedrock_repairs_once_then_gives_up() -> None:
    provider, stub = _bedrock()
    with stub:
        stub.add_response("converse", _converse_reply("not json"), EXPECTED)
        stub.add_response(
            "converse", _converse_reply('{"doc_type":"junk","confidence":0.5}'), EXPECTED
        )
        result, usage = provider.extract(
            prompt_id="p", prompt_version="v1", pages=[], ocr_text=OCR, output_schema=PageLabel
        )
    assert result.doc_type == "junk"
    assert usage.input_tokens == 1800  # both turns counted

    provider, stub = _bedrock()
    stub.add_response("converse", _converse_reply("nope"), EXPECTED)
    stub.add_response("converse", _converse_reply("still nope"), EXPECTED)
    with stub, pytest.raises(LLMOutputError):
        provider.extract(
            prompt_id="p", prompt_version="v1", pages=[], ocr_text=OCR, output_schema=PageLabel
        )


def test_bedrock_truncation_is_an_error() -> None:
    provider, stub = _bedrock()
    stub.add_response("converse", _converse_reply('{"doc', stop="max_tokens"), EXPECTED)
    with stub, pytest.raises(LLMOutputError, match="max_tokens"):
        provider.extract(
            prompt_id="p", prompt_version="v1", pages=[], ocr_text=OCR, output_schema=PageLabel
        )


# ------------------------------------------------------------------ record and replay


class CannedProvider:
    name = "canned"

    def __init__(self) -> None:
        self.calls = 0

    def extract(self, **kwargs: Any) -> tuple[Any, LLMUsage]:
        self.calls += 1
        schema = kwargs["output_schema"]
        return schema(doc_type="referral", confidence=0.9), LLMUsage("canned-1", 10, 2, 0.001, 5)


def test_record_then_replay(tmp_path: Path) -> None:
    store = DirectoryRecordingStore(tmp_path)
    live = CannedProvider()
    recorder = RecordingProvider(live, store)  # type: ignore[arg-type]
    call = {"prompt_id": "classify_page", "prompt_version": "v1", "pages": PAGES, "ocr_text": OCR}
    recorded, _ = recorder.extract(**call, output_schema=PageLabel)

    replay = ReplayProvider(store)
    replayed, usage = replay.extract(**call, output_schema=PageLabel)
    assert replayed == recorded
    assert usage.model == "canned-1"
    assert live.calls == 1

    with pytest.raises(ReplayMissError):
        replay.extract(**{**call, "prompt_version": "v2"}, output_schema=PageLabel)
    with pytest.raises(ReplayMissError):
        replay.extract(**{**call, "ocr_text": OCR + " changed"}, output_schema=PageLabel)


def test_recording_key_depends_on_page_bytes_and_schema() -> None:
    base = {"prompt_id": "p", "prompt_version": "v1", "pages": PAGES, "ocr_text": OCR}
    k1 = recording_key(**base, output_schema=PageLabel)

    class Other(BaseModel):
        x: int

    assert k1 != recording_key(**base, output_schema=Other)
    swapped = [PageImage(page=1, png=b"different"), *PAGES[1:]]
    assert k1 != recording_key(**{**base, "pages": swapped}, output_schema=PageLabel)


# ------------------------------------------------------------------ factory


def test_factory(tmp_path: Path) -> None:
    assert isinstance(build_llm_provider({"FAXFHIR_LLM_RECORD_DIR": str(tmp_path)}), ReplayProvider)
    with pytest.raises(ValueError, match="RECORD_DIR"):
        build_llm_provider({"FAXFHIR_LLM_PROVIDER": "replay"})
    with pytest.raises(ValueError, match="model"):
        build_llm_provider({"FAXFHIR_LLM_PROVIDER": "openai", "OPENAI_API_KEY": "k"})
    rec = build_llm_provider(
        {
            "FAXFHIR_LLM_PROVIDER": "openai",
            "FAXFHIR_OPENAI_MODEL": "test-model",
            "OPENAI_API_KEY": "k",
            "FAXFHIR_LLM_RECORD_DIR": str(tmp_path),
        }
    )
    assert isinstance(rec, RecordingProvider)
    assert rec.name == "openai"
    with pytest.raises(ValueError, match="FAXFHIR_LLM_PROVIDER"):
        build_llm_provider({"FAXFHIR_LLM_PROVIDER": "magic"})


# ------------------------------------------------------------------ real schemas


@pytest.mark.parametrize("schema_name", ["PacketClassification", "ReferralDraft"])
def test_pipeline_schemas_are_valid_openai_strict_schemas(schema_name: str) -> None:
    from openai.lib._parsing._completions import type_to_response_format_param

    from faxfhir_core.classification import PacketClassification
    from faxfhir_core.extraction_draft import ReferralDraft

    schema = {"PacketClassification": PacketClassification, "ReferralDraft": ReferralDraft}[
        schema_name
    ]
    param = type_to_response_format_param(schema)
    assert isinstance(param, dict)
    body = param["json_schema"]
    assert body["strict"] is True
    assert body["schema"]["additionalProperties"] is False


def test_openai_optional_settings_and_safe_errors() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            429, json={"error": {"message": "TESTPATIENT", "code": "insufficient_quota"}}
        )

    provider = OpenAIProvider(
        model="m",
        client=_openai_client(handler),
        reasoning_effort="low",
        image_detail="original",
        prompt_loader=fake_prompt,
    )
    with pytest.raises(LLMError) as err:
        provider.extract(
            prompt_id="classify_page",
            prompt_version="v1",
            pages=PAGES,
            ocr_text=OCR,
            output_schema=PageLabel,
        )
    assert seen["reasoning_effort"] == "low"
    assert seen["messages"][1]["content"][1]["image_url"]["detail"] == "original"
    assert str(err.value) == "OpenAI call failed (RateLimitError, 429, insufficient_quota)"


def test_second_read_switch() -> None:
    assert not second_read_enabled({})
    assert not second_read_enabled({"FAXFHIR_SECOND_READ": "off"})
    assert second_read_enabled({"FAXFHIR_SECOND_READ": "on", "FAXFHIR_LLM_PROVIDER": "openai"})
    with pytest.raises(ValueError, match="vision model"):
        second_read_enabled({"FAXFHIR_SECOND_READ": "on", "FAXFHIR_LLM_PROVIDER": "rules"})
    with pytest.raises(ValueError, match="on or off"):
        second_read_enabled({"FAXFHIR_SECOND_READ": "yes"})


def test_image_only_prompt_carries_no_ocr_block() -> None:
    assert user_text("", [1, 2]) == "Page images attached: 1, 2."
    assert "<ocr_text>" in user_text("DOB", [1])
