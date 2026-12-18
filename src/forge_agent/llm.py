from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMResponse:
    content: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    model: str


class LLMClient(Protocol):
    model: str

    def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[T, LLMResponse]:
        ...


def extract_json_object(raw: str) -> str:
    """Extract the outermost JSON object from raw model output."""
    start = raw.find("{")
    end = raw.rfind("}")
    if start >= 0 and end > start:
        return raw[start : end + 1]
    return raw


class OpenRouterClient:
    """OpenAI-compatible OpenRouter client with structured Pydantic parsing and token telemetry."""

    API_URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "openrouter/free",
        timeout_seconds: float = 45.0,
    ) -> None:
        self.api_key = (api_key or os.getenv("OPENROUTER_API_KEY", "")).strip()
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY is required for OpenRouterClient.")
        self.model = model
        self.timeout_seconds = timeout_seconds

    def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[T, LLMResponse]:
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        full_system = (
            f"{system_prompt}\n\n"
            f"Respond ONLY with a valid JSON object matching this JSON Schema:\n{schema_json}"
        )

        payload = {
            "model": self.model,
            "temperature": 0.15,
            "messages": [
                {"role": "system", "content": full_system},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Title": "ForgeAgent",
        }

        t0 = time.perf_counter()
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(self.API_URL, json=payload, headers=headers)
            resp.raise_for_status()
        latency_ms = int((time.perf_counter() - t0) * 1000)

        data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        parsed = schema.model_validate_json(extract_json_object(raw_content))

        meta = LLMResponse(
            content=raw_content,
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=latency_ms,
            model=data.get("model", self.model),
        )
        return parsed, meta
