from __future__ import annotations

from fastapi import Depends, APIRouter, Query, Response

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import MemoryCreate, MemoryImportIn
from nexus.intelligence.memory import CATEGORIES

router = APIRouter(prefix="/memory", tags=["memory"], dependencies=[Auth])


@router.get("")
def list_memory(
    services=Depends(get_services),
    category: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    include_expired: bool = False,
) -> dict:
    return services.memory.list(
        category=category, limit=limit, offset=offset, include_expired=include_expired
    )


@router.post("")
def create_memory(payload: MemoryCreate, services=Depends(get_services)) -> dict:
    return services.memory.add(
        title=payload.title,
        content=payload.content,
        category=payload.category,
        tags=payload.tags,
        metadata=payload.metadata,
        source=payload.source,
        provenance=payload.provenance,
        importance=payload.importance,
        ttl_days=payload.ttl_days,
    )


@router.get("/categories")
def categories() -> dict:
    return {"categories": list(CATEGORIES)}


@router.get("/search")
async def search_memory(
    services=Depends(get_services),
    q: str = Query(min_length=1, max_length=500),
    category: str | None = None,
    semantic: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    return await services.memory.asearch(q, category=category, limit=limit, semantic=semantic)


@router.delete("/{memory_id}")
def delete_memory(memory_id: str, services=Depends(get_services)) -> dict:
    services.memory.delete(memory_id)
    return {"deleted": memory_id}


@router.get("/export")
def export_memory(services=Depends(get_services), fmt: str = "json", category: str | None = None) -> Response:
    content = services.memory.export(fmt=fmt, category=category)
    media = "application/json" if fmt == "json" else "text/csv"
    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="nexus-memory.{fmt}"'},
    )


@router.post("/import")
def import_memory(payload: MemoryImportIn, services=Depends(get_services)) -> dict:
    return services.memory.import_data(payload.payload)


@router.post("/cleanup")
def cleanup(services=Depends(get_services)) -> dict:
    return {"deleted": services.memory.cleanup_expired()}
