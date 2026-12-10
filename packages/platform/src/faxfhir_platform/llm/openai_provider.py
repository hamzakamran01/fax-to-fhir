"""OpenAI adapter with Structured Outputs (docs/adr/0005-llm-provider-abstraction.md).

``chat.completions.parse`` sends the Pydantic schema as a strict JSON schema, so
the model can only answer in shape; we still validate the parsed object. No tools
are attached. The client is injected so tests run without network.
"""

from __future__ import annotations

import base64
import time
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from faxfhir_core.prompts import load_prompt
from faxfhir_core.providers import LLMUsage, PageImage
from faxfhir_platform.llm.common import (
    LLMError,
    LLMOutputError,
    LLMRefusalError,
    Pricing,
    PromptLoader,
    system_prompt,
    user_text,
)


class OpenAIProvider:
    """:class:`faxfhir_core.providers.LLMProvider` for OpenAI vision models."""

    name = "openai"

    def __init__(
        self,
        *,
        model: str,
        client: Any | None = None,
        api_key: str | None = None,
        pricing: Pricing | None = None,
        image_detail: str = "high",
        reasoning_effort: str | None = None,
        prompt_loader: PromptLoader = load_prompt,
        timeout_seconds: float = 120.0,
    ) -> None:
        if not model:
            raise ValueError("an OpenAI model name is required")
        if client is None:
            from openai import OpenAI

            client = OpenAI(api_key=api_key, timeout=timeout_seconds, max_retries=2)
        self._client: Any = client
        self.model = model
        self._pricing = pricing or Pricing()
        self._detail = image_detail
        self._effort = reasoning_effort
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
        content: list[dict[str, Any]] = [
            {"type": "text", "text": user_text(ocr_text, [p.page for p in pages])}
        ]
        for p in pages:
            b64 = base64.b64encode(p.png).decode("ascii")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}", "detail": self._detail},
                }
            )
        options: dict[str, Any] = {}
        if self._effort:  # unset: the model's own default
            options["reasoning_effort"] = self._effort
        started = time.monotonic()
        try:
            completion = self._client.chat.completions.parse(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": system_prompt(prompt_id, prompt_version, self._load),
                    },
                    {"role": "user", "content": content},
                ],
                response_format=output_schema,
                **options,
            )
        except Exception as exc:
            # SDK errors can include request snippets; keep only the class, status and code.
            detail = [type(exc).__name__]
            detail += [str(v) for n in ("status_code", "code") if (v := getattr(exc, n, None))]
            raise LLMError(f"OpenAI call failed ({', '.join(detail)})") from None
        latency_ms = int((time.monotonic() - started) * 1000)

        message = completion.choices[0].message
        if getattr(message, "refusal", None):
            raise LLMRefusalError("model refused")
        parsed = message.parsed
        if parsed is None:
            raise LLMOutputError("no parsed output")
        result = output_schema.model_validate(parsed.model_dump())
        usage = completion.usage
        in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        out_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        return result, LLMUsage(
            model=str(getattr(completion, "model", self.model) or self.model),
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=self._pricing.cost(in_tok, out_tok),
            latency_ms=latency_ms,
        )
