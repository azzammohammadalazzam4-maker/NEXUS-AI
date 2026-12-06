from __future__ import annotations

from fastapi import Depends, APIRouter

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import CapabilityUpdate, DiscoverRequest, ModelOut
from nexus.errors import NotFoundError
from nexus.providers.base import ALL_CAPABILITIES
from nexus.storage.models import Model, Provider

router = APIRouter(tags=["intelligence"], dependencies=[Auth])


def serialize_model(model: Model, provider_name: str) -> ModelOut:
    return ModelOut(
        id=model.id,
        provider=provider_name,
        name=model.name,
        display_name=model.display_name,
        capabilities=list(model.capabilities or []),
        context_limit=model.context_limit,
        supports_streaming=model.supports_streaming,
        supports_tools=model.supports_tools,
        params_billions=model.params_billions,
        availability=model.availability,
        capability_source=str((model.extra or {}).get("capability_source", "declared")),
        last_checked=model.last_checked,
    )


@router.get("/models", response_model=list[ModelOut])
def list_models(services=Depends(get_services), provider: str | None = None) -> list[ModelOut]:
    with services.db.session() as session:
        query = session.query(Model).join(Provider)
        if provider:
            query = query.filter(Provider.name == provider)
        rows = query.order_by(Provider.name, Model.name).all()
        payload = [serialize_model(row, row.provider.name) for row in rows]
    return payload


@router.post("/models/discover")
async def discover(payload: DiscoverRequest, services=Depends(get_services)) -> dict:
    return await services.discover_models(payload.provider)


@router.patch("/models/{model_id}", response_model=ModelOut)
def set_capabilities(model_id: int, payload: CapabilityUpdate, services=Depends(get_services)) -> ModelOut:
    unknown = [cap for cap in payload.capabilities if cap not in ALL_CAPABILITIES]
    component = services.capabilities.set_capabilities(model_id, payload.capabilities)
    with services.db.session() as session:
        row = session.get(Model, model_id)
        if row is None:
            raise NotFoundError(f"Model {model_id} not found")
        provider_name = row.provider.name
        result = serialize_model(row, provider_name)
    services.audit(
        "model.capabilities",
        target=str(model_id),
        detail={"capabilities": component.capabilities, "unknown_capabilities": unknown},
    )
    return result


@router.get("/capabilities")
def capabilities(services=Depends(get_services)) -> dict:
    return {
        "known": [{"name": name} for name in ALL_CAPABILITIES],
        "registered": services.capabilities.summary(),
        "components": [
            {
                "provider": component.provider_name,
                "kind": component.provider_kind,
                "model": component.model_name,
                "capabilities": component.capabilities,
                "availability": component.availability,
                "context_limit": component.context_limit,
                "local": component.is_local,
                "capability_source": component.capability_source,
            }
            for component in services.capabilities.components()
        ],
    }


@router.get("/intelligence/history")
def intelligence_history(services=Depends(get_services), limit: int = 50) -> dict:
    """Execution history used by the intelligence view."""
    with services.db.session() as session:
        rows = (
            session.query(Model)
            .join(Provider)
            .order_by(Model.last_checked.desc().nullslast())
            .limit(limit)
            .all()
        )
        models = [serialize_model(row, row.provider.name) for row in rows]
    return {"models": models, "feedback": services.feedback.summary()}
