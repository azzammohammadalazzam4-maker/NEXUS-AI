"""Capability registry.

The registry answers a single question: which execution components can serve a
capability right now, and with what measured metadata? It reads from the
database on demand (cheap with SQLite) so there is no stale cache to invalidate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from nexus.errors import NotFoundError
from nexus.providers.base import infer_capabilities
from nexus.storage.models import Model, Provider
from nexus.utils import utcnow

if TYPE_CHECKING:
    from nexus.services import Services


@dataclass
class Component:
    provider_id: int
    provider_name: str
    provider_kind: str
    model_id: int
    model_name: str
    capabilities: list[str] = field(default_factory=list)
    availability: str = "unknown"
    context_limit: int | None = None
    supports_streaming: bool = True
    supports_tools: bool = False
    params_billions: float | None = None
    cost_input_per_1k: float | None = None
    cost_output_per_1k: float | None = None
    is_local: bool = False
    enabled: bool = True
    capability_source: str = "declared"

    def supports(self, capability: str) -> bool:
        if capability in self.capabilities:
            return True
        # "general" is a documented fallback capability for chat models.
        return capability == "general" and "general" in self.capabilities


class CapabilityRegistry:
    def __init__(self, services: Services) -> None:
        self.services = services

    # ------------------------------------------------------------------ read
    def components(self, session: Session | None = None) -> list[Component]:
        own = session is None
        session = session or self.services.db.session_factory()
        try:
            rows = session.scalars(
                select(Model).options(selectinload(Model.provider)).join(Provider)
            ).all()
            result: list[Component] = []
            for model in rows:
                provider = model.provider
                if provider is None:
                    continue
                result.append(
                    Component(
                        provider_id=provider.id,
                        provider_name=provider.name,
                        provider_kind=provider.kind,
                        model_id=model.id,
                        model_name=model.name,
                        capabilities=list(model.capabilities or []),
                        availability=model.availability,
                        context_limit=model.context_limit,
                        supports_streaming=model.supports_streaming,
                        supports_tools=model.supports_tools,
                        params_billions=model.params_billions,
                        cost_input_per_1k=provider.cost_per_1k_input,
                        cost_output_per_1k=provider.cost_per_1k_output,
                        is_local=provider.kind in ("local", "ollama", "mock"),
                        enabled=provider.enabled,
                        capability_source=str((model.extra or {}).get("capability_source", "declared")),
                    )
                )
            return result
        finally:
            if own:
                session.close()

    def for_capability(self, capability: str, *, include_unavailable: bool = False) -> list[Component]:
        candidates = [
            component
            for component in self.components()
            if component.enabled and component.supports(capability)
        ]
        if not include_unavailable:
            candidates = [c for c in candidates if c.availability != "unavailable"]
        return candidates

    def capabilities(self) -> list[str]:
        found: set[str] = set()
        for component in self.components():
            found.update(component.capabilities)
        return sorted(found)

    def summary(self) -> dict:
        components = self.components()
        by_capability: dict[str, int] = {}
        for component in components:
            for capability in component.capabilities:
                by_capability[capability] = by_capability.get(capability, 0) + 1
        return {
            "models": len(components),
            "providers": len({c.provider_name for c in components}),
            "available": sum(1 for c in components if c.availability == "available"),
            "capabilities": [
                {"name": name, "model_count": count} for name, count in sorted(by_capability.items())
            ],
        }

    # ----------------------------------------------------------------- write
    def upsert_models(
        self, session: Session, provider: Provider, discovered: list, *, replace_missing: bool = False
    ) -> list[Model]:
        existing = {model.name: model for model in provider.models}
        saved: list[Model] = []
        for info in discovered:
            model = existing.get(info.name)
            if model is None:
                model = Model(
                    provider_id=provider.id,
                    name=info.name,
                    display_name=info.display_name or info.name,
                    capabilities=info.capabilities or infer_capabilities(info.name),
                    context_limit=info.context_limit,
                    supports_streaming=info.supports_streaming,
                    supports_tools=info.supports_tools,
                    params_billions=info.params_billions,
                    availability="available",
                    last_checked=utcnow(),
                    extra=info.extra or {},
                )
                session.add(model)
            else:
                model.display_name = info.display_name or info.name
                model.context_limit = info.context_limit or model.context_limit
                model.supports_streaming = info.supports_streaming
                model.supports_tools = info.supports_tools
                model.params_billions = info.params_billions or model.params_billions
                model.availability = "available"
                model.last_checked = utcnow()
                if not model.capabilities:
                    model.capabilities = info.capabilities
                model.extra = {**(model.extra or {}), **(info.extra or {})}
            saved.append(model)
        saved_names = {m.name for m in saved}
        if replace_missing:
            for name, model in existing.items():
                if name not in saved_names:
                    model.availability = "unavailable"
                    model.last_checked = utcnow()
        session.flush()
        return saved

    def set_capabilities(self, model_id: int, capabilities: list[str]) -> Component:
        component = next((c for c in self.components() if c.model_id == model_id), None)
        if component is None:
            raise NotFoundError(f"Model {model_id} not found")
        with self.services.db.session() as session:
            model = session.get(Model, model_id)
            if model is None:
                raise NotFoundError(f"Model {model_id} not found")
            model.capabilities = sorted({cap.strip().lower() for cap in capabilities if cap.strip()})
            model.extra = {**(model.extra or {}), "capability_source": "declared"}
        return next(c for c in self.components() if c.model_id == model_id)

    def set_availability(self, model_id: int, availability: str) -> None:
        if availability not in {"available", "unavailable", "unknown"}:
            raise NotFoundError(f"Invalid availability '{availability}'")
        with self.services.db.session() as session:
            model = session.get(Model, model_id)
            if model is None:
                raise NotFoundError(f"Model {model_id} not found")
            model.availability = availability
            model.last_checked = utcnow()


def provider_rows_with_models(session: Session) -> list[Provider]:
    return list(session.scalars(select(Provider).options(selectinload(Provider.models))).all())
