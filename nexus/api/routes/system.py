from __future__ import annotations

from fastapi import Depends, APIRouter, Query
from sqlalchemy import func

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import SettingsUpdate
from nexus.logging_setup import get_recent_logs
from nexus.storage.models import AuditLog, Task

router = APIRouter(tags=["system"], dependencies=[Auth])


@router.get("/metrics")
def metrics(services=Depends(get_services)) -> dict:
    with services.db.session() as session:
        counts = dict(
            session.query(Task.status, func.count(Task.id)).group_by(Task.status).all()
        )
        avg = session.query(func.avg(Task.duration_ms)).filter(Task.status == "completed").scalar()
        total_tokens = session.query(func.count(Task.id)).scalar()
    return {
        "tasks": {
            "by_status": counts,
            "completed_avg_duration_ms": round(float(avg), 1) if avg else None,
            "total": int(total_tokens or 0),
        },
        "runtime": {
            "active_jobs": services.runtime.active_tasks,
            "breakers": services.breakers.state(),
            "uptime_seconds": services.health()["uptime_seconds"],
        },
        "resources": services.resources.snapshot(),
        "routing": services.feedback.summary(),
    }


@router.get("/logs")
def logs(
    services=Depends(get_services),
    limit: int = Query(default=100, ge=1, le=500),
    level: str | None = None,
) -> dict:
    return {"items": get_recent_logs(limit=limit, level=level)}


@router.get("/audit")
def audit(services=Depends(get_services), limit: int = Query(default=100, ge=1, le=500)) -> dict:
    with services.db.session() as session:
        rows = session.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
        return {
            "items": [
                {
                    "id": row.id,
                    "action": row.action,
                    "actor": row.actor,
                    "target": row.target,
                    "outcome": row.outcome,
                    "detail": row.detail,
                    "created_at": row.created_at,
                }
                for row in rows
            ]
        }


@router.get("/settings")
def get_settings(services=Depends(get_services)) -> dict:
    settings = services.settings
    return {
        "default_mode": settings.default_mode,
        "max_concurrent_subtasks": settings.max_concurrent_subtasks,
        "task_timeout_s": settings.task_timeout_s,
        "subtask_timeout_s": settings.subtask_timeout_s,
        "max_task_attempts": settings.max_task_attempts,
        "memory_default_ttl_days": settings.memory_default_ttl_days,
        "log_level": settings.log_level,
        "auth_enabled": settings.auth_enabled,
        "allowed_roots": services.path_policy.describe(),
        "command_execution": services.command_policy.describe(),
    }


@router.put("/settings")
def update_settings(payload: SettingsUpdate, services=Depends(get_services)) -> dict:
    """Runtime-tunable settings. Security boundaries are file/env only and cannot be changed here."""
    settings = services.settings
    changed: dict[str, object] = {}
    for field, value in payload.model_dump(exclude_none=True).items():
        if field == "restrict_provider_keys":
            continue
        if hasattr(settings, field):
            setattr(settings, field, value)
            changed[field] = value
    services.audit("settings.update", detail={"changed": list(changed)})
    return {"updated": changed, "note": "Security boundaries require editing the environment or config file."}


@router.get("/tools")
def list_tools(services=Depends(get_services)):
    return services.tools.list()


@router.post("/tools/{tool_id}/run")
async def run_tool(tool_id: str, arguments: dict, services=Depends(get_services)) -> dict:
    result = await services.tools.execute(tool_id, arguments)
    return {
        "ok": result.ok,
        "data": result.data,
        "error": result.error,
        "duration_ms": result.duration_ms,
    }


@router.get("/plugins")
def plugins(services=Depends(get_services)) -> dict:
    return {"loaded": services.plugins.list_loaded(), "last_discovery": services.plugin_report}
