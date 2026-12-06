from __future__ import annotations

import asyncio
import json

from fastapi import Depends, APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import EventOut, TaskCreate, TaskList, TaskOut
from nexus.errors import NotFoundError

router = APIRouter(prefix="/tasks", tags=["tasks"], dependencies=[Auth])


@router.post("", response_model=TaskOut)
async def create_task(payload: TaskCreate, services=Depends(get_services)) -> dict:
    return await services.runtime.submit(
        payload.request,
        mode=payload.mode,
        priority=payload.priority,
        constraints=payload.constraints,
        wait=payload.wait,
    )


@router.get("", response_model=TaskList)
def list_tasks(
    services=Depends(get_services),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    data = services.runtime.list_tasks(status=status_filter, limit=limit, offset=offset)
    return {"items": data["items"], "limit": limit, "offset": offset}


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: str, services=Depends(get_services)) -> dict:
    return services.runtime.get(task_id)


@router.post("/{task_id}/cancel", response_model=TaskOut)
async def cancel_task(task_id: str, services=Depends(get_services)) -> dict:
    return await services.runtime.cancel(task_id)


@router.get("/{task_id}/events", response_model=list[EventOut])
def task_events(task_id: str, services=Depends(get_services), after_id: int = 0):
    services.runtime.get(task_id)  # 404 for unknown task
    return services.runtime.events(task_id, after_id=after_id)


@router.get("/{task_id}/verifications")
def task_verifications(task_id: str, services=Depends(get_services)) -> dict:
    services.runtime.get(task_id)
    return {"task_id": task_id, "reports": services.verifier.history(task_id)}


@router.get("/{task_id}/events/stream")
async def stream_events(task_id: str, request: Request, services=Depends(get_services)) -> StreamingResponse:
    services.runtime.get(task_id)

    async def generator():
        last_id = 0
        for event in services.runtime.events(task_id):
            last_id = event["id"] or last_id
            yield f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"
        queue = services.bus.subscribe(task_id)
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"
        finally:
            services.bus.unsubscribe(queue, task_id)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{task_id}/wait", response_model=TaskOut)
async def wait_task(task_id: str, services=Depends(get_services), timeout_s: float = 120.0) -> dict:
    async with asyncio.timeout(timeout_s):
        while True:
            task = services.runtime.get(task_id)
            if task["status"] in ("completed", "failed", "cancelled"):
                return task
            await asyncio.sleep(0.25)
    raise NotFoundError("Task did not finish within the wait timeout")
