"""Ollama provider (local inference)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx

from nexus.errors import ProviderError, ProviderUnavailable
from nexus.logging_setup import get_logger
from nexus.providers.base import ChatResult, ModelInfo, Provider
from nexus.utils import Timer

logger = get_logger(__name__)


def _parse_ollama_model(entry: dict[str, Any]) -> ModelInfo:
    details = entry.get("details") or {}
    name = entry.get("name") or entry.get("model") or "unknown"
    params = details.get("parameter_size")
    params_billions = None
    if isinstance(params, str) and params.upper().endswith("B"):
        try:
            params_billions = float(params[:-1])
        except ValueError:
            params_billions = None
    return ModelInfo(
        name=name,
        display_name=name,
        context_limit=entry.get("context_length"),
        supports_streaming=True,
        supports_tools=False,
        params_billions=params_billions,
        extra={"family": details.get("family"), "quantization": details.get("quantization_level")},
    )


class OllamaProvider(Provider):
    kind = "local"

    @property
    def base_url(self) -> str:  # type: ignore[override]
        return self._base_url

    @base_url.setter
    def base_url(self, value: str) -> None:
        self._base_url = value.rstrip("/")

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout_s)

    async def list_models(self) -> list[ModelInfo]:
        try:
            async with self._client() as client:
                response = await client.get("/api/tags")
                response.raise_for_status()
                payload = response.json()
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Ollama endpoint unreachable: {exc}") from exc
        return [_parse_ollama_model(entry) for entry in payload.get("models", [])]

    async def health(self) -> tuple[bool, str]:
        try:
            async with self._client() as client:
                response = await client.get("/api/tags", timeout=min(self.timeout_s, 10))
                if response.status_code == 200:
                    count = len(response.json().get("models", []))
                    return True, f"connected, {count} model(s) available"
                return False, f"unexpected status {response.status_code}"
        except httpx.HTTPError as exc:
            return False, f"unreachable: {exc}"

    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        response_format: dict | None = None,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        if response_format and response_format.get("type") == "json_object":
            payload["format"] = "json"
        with Timer() as timer:
            try:
                async with self._client() as client:
                    response = await client.post("/api/chat", json=payload)
                    if response.status_code >= 400:
                        raise ProviderError(
                            f"Ollama returned HTTP {response.status_code}",
                            details={"body": response.text[:400]},
                        )
                    data = response.json()
            except httpx.TimeoutException as exc:
                raise ProviderError(f"Ollama request timed out after {self.timeout_s}s") from exc
            except httpx.HTTPError as exc:
                raise ProviderUnavailable(f"Ollama request failed: {exc}") from exc
        text = (data.get("message") or {}).get("content", "")
        return ChatResult(
            text=text,
            provider_name=self.name,
            model_name=data.get("model", model),
            latency_ms=timer.elapsed_ms,
            usage={
                "prompt_tokens": data.get("prompt_eval_count"),
                "completion_tokens": data.get("eval_count"),
            },
            raw={"done_reason": data.get("done_reason")},
        )

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature},
        }
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        import json

        async with self._client() as client:
            async with client.stream("POST", "/api/chat", json=payload) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    raise ProviderError(
                        f"Ollama stream returned HTTP {response.status_code}",
                        details={"body": body[:400].decode("utf-8", "replace")},
                    )
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    content = (chunk.get("message") or {}).get("content")
                    if content:
                        yield content
                    if chunk.get("done"):
                        break
