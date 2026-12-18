from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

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
    """OpenAI-compatible OpenRouter client with schema repair retry and token telemetry."""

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
        self._http = httpx.Client(timeout=self.timeout_seconds)

    def _post(self, messages: list[dict[str, str]]) -> tuple[str, int, int, int, str]:
        payload = {
            "model": self.model,
            "temperature": 0.15,
            "messages": messages,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Title": "ForgeAgent",
        }
        t0 = time.perf_counter()
        resp = self._http.post(self.API_URL, json=payload, headers=headers)
        resp.raise_for_status()
        latency_ms = int((time.perf_counter() - t0) * 1000)

        data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        return (
            raw_content,
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
            latency_ms,
            data.get("model", self.model),
        )

    def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[T, LLMResponse]:
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        full_system = (
            f"{system_prompt}\n\n"
            f"Respond ONLY with a valid JSON object matching this JSON Schema:\n{schema_json}"
        )
        messages = [
            {"role": "system", "content": full_system},
            {"role": "user", "content": user_prompt},
        ]

        raw_content, p_tok, c_tok, lat_ms, used_model = self._post(messages)
        try:
            parsed = schema.model_validate_json(extract_json_object(raw_content))
        except (ValidationError, ValueError) as first_err:
            # 1-retry schema repair loop
            repair_messages = [
                *messages,
                {"role": "assistant", "content": raw_content},
                {
                    "role": "user",
                    "content": (
                        f"Your JSON failed schema validation:\n{first_err}\n\n"
                        "Return ONLY the corrected raw JSON object."
                    ),
                },
            ]
            raw2, p2, c2, lat2, used_model = self._post(repair_messages)
            parsed = schema.model_validate_json(extract_json_object(raw2))
            raw_content = raw2
            p_tok += p2
            c_tok += c2
            lat_ms += lat2

        meta = LLMResponse(
            content=raw_content,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=lat_ms,
            model=used_model,
        )
        return parsed, meta


class DemoLLMClient:
    """Offline demo client simulating a 2-attempt self-healing multi-agent run."""

    def __init__(self, model: str = "demo/offline-simulator") -> None:
        self.model = model

    def complete_json(self, system_prompt: str, user_prompt: str, schema: type[T]) -> tuple[T, LLMResponse]:
        from forge_agent.schemas import ArchitecturePlan, CodeBundle, FileSpec, GeneratedFile

        if schema is ArchitecturePlan:
            plan = ArchitecturePlan(
                app_name="demo-app",
                summary="Offline self-healing demo module with pytest suite.",
                files=[
                    FileSpec(path="app.py", purpose="Core business logic"),
                    FileSpec(path="test_app.py", purpose="Verification tests"),
                ],
                test_command="pytest -q",
            )
            return plan, LLMResponse("{}", 140, 65, 18, self.model)  # type: ignore[return-value]

        if "Failing Command:" in user_prompt:
            bundle = CodeBundle(
                files=[
                    GeneratedFile(
                        path="app.py",
                        content="def compute_total(price: float, qty: int) -> float:\n    return round(price * qty, 2)\n",
                    )
                ],
                notes="Fixed operator from + to * in compute_total.",
            )
            return bundle, LLMResponse("{}", 210, 80, 24, self.model)  # type: ignore[return-value]

        bundle = CodeBundle(
            files=[
                GeneratedFile(
                    path="app.py",
                    content="def compute_total(price: float, qty: int) -> float:\n    return round(price + qty, 2)\n",
                ),
                GeneratedFile(
                    path="test_app.py",
                    content=(
                        "from app import compute_total\n\n"
                        "def test_compute_total():\n"
                        "    assert compute_total(12.5, 3) == 37.5\n"
                    ),
                ),
            ]
        )
        return bundle, LLMResponse("{}", 190, 95, 22, self.model)  # type: ignore[return-value]
