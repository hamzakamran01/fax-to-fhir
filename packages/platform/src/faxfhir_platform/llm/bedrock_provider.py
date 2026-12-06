"""Claude on Amazon Bedrock through the Converse API (ADR 0005).

Tool-free: the JSON schema goes into the system prompt and the reply is parsed
and validated with Pydantic. One repair turn is allowed when the reply does not
validate; the repair message names only the error class, never field values.
The boto3 client is injected so tests run with botocore's Stubber.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from faxfhir_core.prompts import load_prompt
from faxfhir_core.providers import LLMUsage, PageImage
from faxfhir_platform.llm.common import (
    LLMError,
    LLMOutputError,
    Pricing,
    PromptLoader,
    parse_json_output,
    system_prompt,
    user_text,
)

REPAIR_TEXT = (
    "Your previous reply did not validate against the JSON schema. Reply again with only "
    "one JSON object that matches the schema exactly."
)


class BedrockProvider:
    """:class:`faxfhir_core.providers.LLMProvider` for Claude models on Bedrock."""

    name = "bedrock"

    def __init__(
        self,
        *,
        model_id: str,
        client: Any | None = None,
        region_name: str | None = None,
        pricing: Pricing | None = None,
        max_tokens: int = 8192,
        repair_attempts: int = 1,
        prompt_loader: PromptLoader = load_prompt,
    ) -> None:
        if not model_id:
            raise ValueError("a Bedrock model id is required")
        if client is None:
            import boto3

            client = boto3.client("bedrock-runtime", region_name=region_name)
        self._client = client
        self.model = model_id
        self._pricing = pricing or Pricing()
        self._max_tokens = max_tokens
        self._repairs = repair_attempts
        self._load = prompt_loader

    def extract[M: BaseModel](
        self,
        *,
        prompt_id: str,
        prompt_version: str,
        pages: Sequence[PageImage],
        ocr_text: str,
        output_schema: type[M],
    ) -> tuple[M, LLMUsage]:
        schema_json = json.dumps(output_schema.model_json_schema(), separators=(",", ":"))
        system = (
            f"{system_prompt(prompt_id, prompt_version, self._load)}\n\n"
            "Reply with exactly one JSON object, no prose, matching this JSON schema:\n"
            f"{schema_json}"
        )
        content: list[dict[str, Any]] = [{"text": user_text(ocr_text, [p.page for p in pages])}]
        content += [{"image": {"format": "png", "source": {"bytes": p.png}}} for p in pages]
        messages: list[dict[str, Any]] = [{"role": "user", "content": content}]

        in_tok = out_tok = 0
        started = time.monotonic()
        for attempt in range(self._repairs + 1):
            reply = self._converse(system, messages)
            usage = reply.get("usage", {})
            in_tok += int(usage.get("inputTokens", 0))
            out_tok += int(usage.get("outputTokens", 0))
            text = "".join(
                part.get("text", "") for part in reply["output"]["message"].get("content", [])
            )
            try:
                result = parse_json_output(text, output_schema)
            except LLMOutputError:
                if attempt == self._repairs:
                    raise
                messages += [
                    {"role": "assistant", "content": [{"text": text}]},
                    {"role": "user", "content": [{"text": REPAIR_TEXT}]},
                ]
                continue
            return result, LLMUsage(
                model=self.model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=self._pricing.cost(in_tok, out_tok),
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        raise LLMOutputError("no valid output")  # pragma: no cover - loop always returns or raises

    def _converse(self, system: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            reply: dict[str, Any] = self._client.converse(
                modelId=self.model,
                system=[{"text": system}],
                messages=messages,
                inferenceConfig={"maxTokens": self._max_tokens, "temperature": 0.0},
            )
        except Exception as exc:
            raise LLMError(f"Bedrock call failed ({type(exc).__name__})") from None
        if reply.get("stopReason") == "max_tokens":
            raise LLMOutputError("output truncated at max_tokens")
        return reply
