"""OpenAI-compatible provider.

Works with hosted OpenAI-compatible APIs and local servers that implement the
same contract (llama.cpp server, LM Studio, vLLM, LocalAI, ...). A cloud
provider is constructed with ``endpoint_kind="cloud"``; the same class is used
locally so the core engine never needs to know which vendor is behind it.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from nexus.errors import ProviderError, ProviderUnavailable
from nexus.providers.base import ChatResult, ModelInfo, Provider
from nexus.utils import Timer


class OpenAICompatibleProvider(Provider):
    kind = "cloud"

    def __init__(self, *args, endpoint_kind: str = "cloud", **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.kind = endpoint_kind
        self._api_key = kwargs.get("api_key", "") or self._api_key

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _client(self) -> httpx.AsyncClient:
        base = self.base_url or "https://api.openai.com/v1"
        if not base.endswith("/v1") and "/v1" not in base:
            base = f"{base}/v1"
        return httpx.AsyncClient(base_url=base, timeout=self.timeout_s)

    async def list_models(self) -> list[ModelInfo]:
        try:
            async with self._client() as client:
                response = await client.get("/models", headers=self._headers())
                if response.status_code >= 400:
                    raise ProviderError(
                        f"Model discovery failed with HTTP {response.status_code}",
                        details={"body": response.text[:300]},
                    )
                payload = response.json()
        except httpx.HTTPError as exc:
            raise ProviderUnavailable(f"Endpoint unreachable: {exc}") from exc
        models: list[ModelInfo] = []
        for entry in payload.get("data", []):
            name = entry.get("id", "")
            if not name:
                continue
            models.append(ModelInfo(name=name, extra={"owned_by": entry.get("owned_by")}))
        return models

    async def health(self) -> tuple[bool, str]:
        try:
            async with self._client() as client:
                response = await client.get(
                    "/models", headers=self._headers(), timeout=min(self.timeout_s, 10)
                )
                if response.status_code == 200:
                    return True, "connected"
                if response.status_code in (401, 403):
                    return False, "authentication failed"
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
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if response_format:
            payload["response_format"] = response_format
        with Timer() as timer:
            try:
                async with self._client() as client:
                    response = await client.post(
                        "/chat/completions", json=payload, headers=self._headers()
                    )
                    if response.status_code == 429:
                        raise ProviderError(
                            "Provider rate limit reached",
                            details={"retry_after": response.headers.get("retry-after")},
                        )
                    if response.status_code >= 400:
                        raise ProviderError(
                            f"Provider returned HTTP {response.status_code}",
                            details={"body": response.text[:400]},
                        )
                    data = response.json()
            except httpx.TimeoutException as exc:
                raise ProviderError(f"Request timed out after {self.timeout_s}s") from exc
            except httpx.HTTPError as exc:
                raise ProviderUnavailable(f"Request failed: {exc}") from exc
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Malformed completion payload", details={"keys": list(data)}) from exc
        return ChatResult(
            text=text,
            provider_name=self.name,
            model_name=data.get("model", model),
            latency_ms=timer.elapsed_ms,
            usage=data.get("usage") or {},
            raw={"finish_reason": data.get("choices", [{}])[0].get("finish_reason")},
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
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        async with self._client() as client:
            async with client.stream(
                "POST", "/chat/completions", json=payload, headers=self._headers()
            ) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    raise ProviderError(
                        f"Stream returned HTTP {response.status_code}",
                        details={"body": body[:300].decode("utf-8", "replace")},
                    )
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if not chunk or chunk == "[DONE]":
                        continue
                    try:
                        data = json.loads(chunk)
                        delta = data["choices"][0].get("delta", {}).get("content")
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue
                    if delta:
                        yield delta

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        async with self._client() as client:
            response = await client.post(
                "/embeddings", json={"model": model, "input": texts}, headers=self._headers()
            )
            if response.status_code >= 400:
                raise ProviderError(
                    f"Embedding request failed with HTTP {response.status_code}",
                    details={"body": response.text[:300]},
                )
            payload = response.json()
        return [item["embedding"] for item in payload.get("data", [])]
