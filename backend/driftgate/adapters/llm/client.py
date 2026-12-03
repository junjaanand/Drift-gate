import asyncio
import hashlib
import json
import random
import time
from dataclasses import dataclass
from typing import Any

import httpx


class LLMUnavailableError(RuntimeError):
    """Raised when LLM API is unconfigured, circuit-broken, or exhausted retries."""


@dataclass(frozen=True)
class LLMResponse:
    content: dict[str, Any]
    model: str
    tokens_in: int
    tokens_out: int
    cost_micros: int
    latency_ms: int
    prompt_hash: str


class ResilientLLMClient:
    """Provider-agnostic structured JSON LLM client with retry, fallback, and circuit breaker."""

    def __init__(
        self,
        *,
        provider: str,
        api_key: str,
        primary_model: str,
        fallback_model: str = "",
        timeout_s: float = 25.0,
    ) -> None:
        self.provider = provider.lower().strip()
        self.api_key = api_key.strip()
        self.primary_model = primary_model.strip()
        self.fallback_model = fallback_model.strip()
        self.timeout_s = timeout_s
        self._failures = 0
        self._breaker_open_until = 0.0

    def breaker_open(self) -> bool:
        return time.monotonic() < self._breaker_open_until

    def _record_success(self) -> None:
        self._failures = 0
        self._breaker_open_until = 0.0

    def _record_failure(self) -> None:
        self._failures += 1
        if self._failures >= 5:
            self._breaker_open_until = time.monotonic() + 60.0

    @staticmethod
    def compute_prompt_hash(model: str, system_prompt: str, user_payload: str, schema: dict) -> str:
        raw = json.dumps(
            {"model": model, "system": system_prompt, "user": user_payload, "schema": schema},
            sort_keys=True,
        ).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    @staticmethod
    def estimate_cost_micros(tokens_in: int, tokens_out: int) -> int:
        # Conservative planning estimate (~$3/M in, ~$15/M out in microdollars)
        return int(tokens_in * 3 + tokens_out * 15)

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
        model: str | None = None,
    ) -> LLMResponse:
        if not self.api_key:
            raise LLMUnavailableError("LLM_API_KEY is not configured")
        if self.breaker_open():
            raise LLMUnavailableError("LLM circuit breaker is open")

        models_to_try = [model or self.primary_model]
        if self.fallback_model and self.fallback_model not in models_to_try:
            models_to_try.append(self.fallback_model)

        last_err: Exception | None = None
        for m in models_to_try:
            for attempt in range(3):
                t0 = time.monotonic()
                try:
                    parsed, t_in, t_out = await self._call_provider(
                        model=m,
                        system_prompt=system_prompt,
                        user_payload=user_payload,
                        json_schema=json_schema,
                    )
                    latency_ms = int((time.monotonic() - t0) * 1000)
                    self._record_success()
                    return LLMResponse(
                        content=parsed,
                        model=m,
                        tokens_in=t_in,
                        tokens_out=t_out,
                        cost_micros=self.estimate_cost_micros(t_in, t_out),
                        latency_ms=latency_ms,
                        prompt_hash=self.compute_prompt_hash(
                            m, system_prompt, user_payload, json_schema
                        ),
                    )
                except httpx.HTTPStatusError as exc:
                    body_preview = exc.response.text[:300].replace("\n", " ")
                    last_err = LLMUnavailableError(
                        f"HTTP {exc.response.status_code} for model={m!r}: {body_preview}"
                    )
                    code = exc.response.status_code
                    if code == 429 or code >= 500:
                        delay = (0.6 * (2**attempt)) * random.uniform(0.8, 1.2)
                        await asyncio.sleep(delay)
                        continue
                    break
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    last_err = exc
                    await asyncio.sleep(0.4 * (attempt + 1))

        self._record_failure()
        raise LLMUnavailableError(f"LLM failed across providers/retries: {last_err}")

    async def _call_provider(
        self,
        *,
        model: str,
        system_prompt: str,
        user_payload: str,
        json_schema: dict[str, Any],
    ) -> tuple[dict[str, Any], int, int]:
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            if self.provider == "anthropic":
                resp = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": self.api_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": model,
                        "max_tokens": 2048,
                        "temperature": 0,
                        "system": system_prompt,
                        "tools": [
                            {
                                "name": "emit_mapping_patch",
                                "description": "Emit constrained declarative driftgate.map/1 patch",
                                "input_schema": json_schema,
                            }
                        ],
                        "tool_choice": {"type": "tool", "name": "emit_mapping_patch"},
                        "messages": [{"role": "user", "content": user_payload}],
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                tool_block = next(b for b in body.get("content", []) if b.get("type") == "tool_use")
                usage = body.get("usage", {})
                return (
                    dict(tool_block["input"]),
                    int(usage.get("input_tokens", 0)),
                    int(usage.get("output_tokens", 0)),
                )

            if self.provider in {"openai", "groq"}:
                url = (
                    "https://api.groq.com/openai/v1/chat/completions"
                    if self.provider == "groq"
                    else "https://api.openai.com/v1/chat/completions"
                )
                sys_msg = system_prompt
                resp_format: dict[str, Any]
                if self.provider == "groq":
                    sys_msg = (
                        f"{system_prompt}\n\nReturn ONLY a JSON object strictly conforming to:\n"
                        f"{json.dumps(json_schema)}"
                    )
                    resp_format = {"type": "json_object"}
                else:
                    resp_format = {
                        "type": "json_schema",
                        "json_schema": {
                            "name": "mapping_patch",
                            "strict": True,
                            "schema": json_schema,
                        },
                    }
                resp = await client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "temperature": 0,
                        "response_format": resp_format,
                        "messages": [
                            {"role": "system", "content": sys_msg},
                            {"role": "user", "content": user_payload},
                        ],
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                raw_text = (body["choices"][0]["message"].get("content") or "").strip()
                if raw_text.startswith("```"):
                    lines = [ln for ln in raw_text.splitlines() if not ln.strip().startswith("```")]
                    raw_text = "\n".join(lines).strip()
                usage = body.get("usage", {})
                return (
                    json.loads(raw_text),
                    int(usage.get("prompt_tokens", 0)),
                    int(usage.get("completion_tokens", 0)),
                )

            if self.provider == "gemini":
                url = (
                    f"https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{model}:generateContent?key={self.api_key}"
                )
                resp = await client.post(
                    url,
                    json={
                        "system_instruction": {"parts": [{"text": system_prompt}]},
                        "contents": [{"parts": [{"text": user_payload}]}],
                        "generationConfig": {
                            "temperature": 0,
                            "responseMimeType": "application/json",
                            "responseSchema": json_schema,
                        },
                    },
                )
                resp.raise_for_status()
                body = resp.json()
                raw_text = body["candidates"][0]["content"]["parts"][0]["text"]
                usage = body.get("usageMetadata", {})
                return (
                    json.loads(raw_text),
                    int(usage.get("promptTokenCount", 0)),
                    int(usage.get("candidatesTokenCount", 0)),
                )

            raise ValueError(f"Unsupported LLM_PROVIDER={self.provider!r}")
