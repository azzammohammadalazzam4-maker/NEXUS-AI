"""Provider factory.

Adapters register themselves here. Adding a provider means adding a class and
one registry entry, never touching the runtime, router, or API.
"""

from __future__ import annotations

from collections.abc import Callable

from nexus.errors import ConfigError
from nexus.providers.base import Provider
from nexus.providers.mock import MockProvider
from nexus.providers.ollama import OllamaProvider
from nexus.providers.openai_compat import OpenAICompatibleProvider

AdapterFactory = Callable[..., Provider]

_REGISTRY: dict[str, AdapterFactory] = {}


def register_adapter(kind: str, factory: AdapterFactory) -> None:
    _REGISTRY[kind] = factory


def register_builtin_adapters() -> None:
    register_adapter("ollama", lambda **kw: OllamaProvider(**kw))
    register_adapter(
        "openai_compatible",
        lambda **kw: OpenAICompatibleProvider(endpoint_kind=kw.pop("endpoint_kind", "cloud"), **kw),
    )
    register_adapter("openai", lambda **kw: OpenAICompatibleProvider(**kw))
    register_adapter("mock", lambda **kw: MockProvider(**kw))


def available_kinds() -> list[str]:
    return sorted(_REGISTRY)


def build_provider(
    kind: str,
    *,
    name: str,
    base_url: str = "",
    api_key: str = "",
    timeout_s: float = 60.0,
    extra: dict | None = None,
) -> Provider:
    if kind not in _REGISTRY:
        raise ConfigError(
            f"Unknown provider kind '{kind}'",
            details={"available_kinds": available_kinds()},
        )
    return _REGISTRY[kind](
        name=name,
        base_url=base_url,
        api_key=api_key,
        timeout_s=timeout_s,
        extra=extra or {},
    )


register_builtin_adapters()
