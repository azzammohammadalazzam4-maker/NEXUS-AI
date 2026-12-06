from __future__ import annotations

from fastapi import Depends, APIRouter, status

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import ProviderCreate, ProviderOut, ProviderUpdate
from nexus.errors import NotFoundError, ValidationFailure
from nexus.storage.models import Provider
from nexus.utils import redact, utcnow

router = APIRouter(prefix="/providers", tags=["providers"], dependencies=[Auth])


def serialize_provider(services, row: Provider) -> ProviderOut:
    return ProviderOut(
        name=row.name,
        kind=row.kind,
        base_url=row.base_url,
        enabled=row.enabled,
        timeout_s=row.timeout_s,
        last_status=row.last_status,
        last_error=redact(row.last_error) if row.last_error else None,
        last_checked=row.last_checked,
        has_api_key=bool(row.api_key_enc),
        api_key_hint=services.secrets.mask(row.api_key_enc) if row.api_key_enc else "",
        cost_per_1k_input=row.cost_per_1k_input,
        cost_per_1k_output=row.cost_per_1k_output,
        model_count=len(row.models),
        created_at=row.created_at,
    )


@router.get("", response_model=list[ProviderOut])
def list_providers(services=Depends(get_services)) -> list[ProviderOut]:
    with services.db.session() as session:
        rows = session.query(Provider).order_by(Provider.name).all()
        session.expunge_all()
    return [serialize_provider(services, row) for row in rows]


@router.post("", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
def create_provider(payload: ProviderCreate, services=Depends(get_services)) -> ProviderOut:
    if payload.kind != "mock" and not payload.base_url:
        raise ValidationFailure("base_url is required for this provider kind")
    with services.db.session() as session:
        existing = session.query(Provider).filter(Provider.name == payload.name).one_or_none()
        if existing:
            raise ValidationFailure(f"Provider '{payload.name}' already exists")
        row = Provider(
            name=payload.name,
            kind=payload.kind,
            base_url=payload.base_url.rstrip("/"),
            api_key_enc=services.secrets.encrypt(payload.api_key) if payload.api_key else None,
            enabled=payload.enabled,
            timeout_s=payload.timeout_s,
            cost_per_1k_input=payload.cost_per_1k_input,
            cost_per_1k_output=payload.cost_per_1k_output,
            extra=payload.extra,
        )
        session.add(row)
        session.flush()
        session.expunge(row)
        services.audit("provider.create", target=payload.name, detail={"kind": payload.kind})
        return serialize_provider(services, row)


@router.get("/{name}", response_model=ProviderOut)
def get_provider(name: str, services=Depends(get_services)) -> ProviderOut:
    with services.db.session() as session:
        row = session.query(Provider).filter(Provider.name == name).one_or_none()
        if row is None:
            raise NotFoundError(f"Provider '{name}' not found")
        session.expunge(row)
        return serialize_provider(services, row)


@router.patch("/{name}", response_model=ProviderOut)
def update_provider(name: str, payload: ProviderUpdate, services=Depends(get_services)) -> ProviderOut:
    with services.db.session() as session:
        row = session.query(Provider).filter(Provider.name == name).one_or_none()
        if row is None:
            raise NotFoundError(f"Provider '{name}' not found")
        if payload.base_url is not None:
            row.base_url = payload.base_url.rstrip("/")
        if payload.api_key is not None:
            row.api_key_enc = services.secrets.encrypt(payload.api_key) if payload.api_key else None
        if payload.enabled is not None:
            row.enabled = payload.enabled
        if payload.timeout_s is not None:
            row.timeout_s = payload.timeout_s
        if payload.cost_per_1k_input is not None:
            row.cost_per_1k_input = payload.cost_per_1k_input
        if payload.cost_per_1k_output is not None:
            row.cost_per_1k_output = payload.cost_per_1k_output
        if payload.extra is not None:
            row.extra = payload.extra
        session.flush()
        session.expunge(row)
        services.audit("provider.update", target=name, detail={"fields": list(payload.model_dump(exclude_none=True))})
        return serialize_provider(services, row)


@router.delete("/{name}")
def delete_provider(name: str, services=Depends(get_services)) -> dict:
    with services.db.session() as session:
        row = session.query(Provider).filter(Provider.name == name).one_or_none()
        if row is None:
            raise NotFoundError(f"Provider '{name}' not found")
        session.delete(row)
    services.audit("provider.delete", target=name, outcome="ok")
    return {"detail": "Provider deleted"}



@router.post("/{name}/test")
async def test_provider(name: str, services=Depends(get_services)) -> dict:
    with services.db.session() as session:
        row = session.query(Provider).filter(Provider.name == name).one_or_none()
        if row is None:
            raise NotFoundError(f"Provider '{name}' not found")
        provider = services.provider_instance(row)
        assert provider is not None
        healthy, message = await provider.health()
        row.last_status = "connected" if healthy else "error"
        row.last_error = None if healthy else redact(message)
        row.last_checked = utcnow()
    services.audit("provider.test", target=name, outcome="ok" if healthy else "failed")
    return {"provider": name, "healthy": healthy, "message": redact(message)}
