"""Provider abstraction shared by local and cloud backends.

A provider knows how to talk to one endpoint. It exposes discovered model
metadata, health checks, and chat calls. Capability metadata is either read
from the endpoint or inferred from the model name; it is never invented as a
benchmark measurement.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from nexus.utils import Timer

CAPABILITY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "coding": ("code", "coder", "codestral", "starcoder", "deepseek-coder", "qwen2.5-coder"),
    "math": ("math", "mathstral", "deepseek-math"),
    "reasoning": ("reason", "r1", "thinking", "o1", "o3", "qwq"),
    "summarization": ("summar", "sum"),
    "translation": ("translat", "nllb", "seamless"),
    "vision": ("vision", "vl", "llava", "multimodal"),
    "embedding": ("embed", "bge", "e5-", "nomic"),
    "tools": ("functionary", "tool", "hermes", "mistral-nemo"),
}

ALL_CAPABILITIES = (
    "general",
    "reasoning",
    "coding",
    "math",
    "summarization",
    "extraction",
    "instruction_following",
    "structured_output",
    "arabic",
    "english",
    "vision",
    "embedding",
    "tools",
)


def infer_capabilities(model_name: str) -> list[str]:
    """Heuristic capability inference from a model name.

    The result is metadata, not a measurement: it is stored with
    ``extra["capability_source"] = "heuristic"`` so routing explanations stay
    honest, and users can override it through the models API/CLI.
    """
    lowered = model_name.lower()
    caps: list[str] = ["general", "instruction_following", "english"]
    for capability, needles in CAPABILITY_KEYWORDS.items():
        if any(needle in lowered for needle in needles):
            caps.append(capability)
    if not re.search(r"[a-z]", lowered):
        return ["general"]
    return sorted(set(caps))


@dataclass
class ModelInfo:
    name: str
    display_name: str = ""
    capabilities: list[str] = field(default_factory=list)
    context_limit: int | None = None
    supports_streaming: bool = True
    supports_tools: bool = False
    params_billions: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.display_name:
            self.display_name = self.name
        if not self.capabilities:
            self.capabilities = infer_capabilities(self.name)
            self.extra.setdefault("capability_source", "heuristic")


@dataclass
class ChatResult:
    text: str
    provider_name: str
    model_name: str
    latency_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


class Provider(ABC):
    kind: str = "base"

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str = "",
        timeout_s: float = 60.0,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self.timeout_s = timeout_s
        self.extra = extra or {}

    def __repr__(self) -> str:  # never leak credentials through repr()
        return f"<{type(self).__name__} name={self.name} base_url={self.base_url}>"

    @property
    def is_local(self) -> bool:
        return self.kind == "local"

    @property
    def is_cloud(self) -> bool:
        return self.kind == "cloud"

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]: ...

    @abstractmethod
    async def health(self) -> tuple[bool, str]: ...

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        response_format: dict | None = None,
    ) -> ChatResult: ...

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """Default streaming fallback: emit the full answer once."""
        result = await self.chat(messages, model, temperature, max_tokens)
        yield result.text

    async def embed(self, texts: list[str], model: str) -> list[list[float]]:
        raise NotImplementedError(f"{self.name} does not expose embeddings")

    def estimate_cost(self, prompt_tokens: int, completion_tokens: int) -> float | None:
        """Cost in USD for a call, or None when pricing is not configured."""
        rates = self.extra.get("pricing")
        if not rates:
            return None
        input_rate = float(rates.get("input_per_1k", 0.0))
        output_rate = float(rates.get("output_per_1k", 0.0))
        return round(prompt_tokens / 1000 * input_rate + completion_tokens / 1000 * output_rate, 6)


def timed(result_factory):
    """Decorator helper kept small: chat implementations measure their own latency."""

    async def wrapper(*args, **kwargs):
        with Timer() as timer:
            result = await result_factory(*args, **kwargs)
        result.latency_ms = timer.elapsed_ms
        return result

    return wrapper
