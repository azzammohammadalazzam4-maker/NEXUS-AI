from __future__ import annotations

import platform
import sys

from fastapi import Depends, APIRouter

from nexus.api.deps import Auth, get_services
from nexus.api.schemas import SystemInfo
from nexus.providers.factory import available_kinds
from nexus.version import __version__

router = APIRouter(tags=["system"], dependencies=[Auth])


@router.get("/health")
def health(services=Depends(get_services)) -> dict:
    return services.health()


@router.get("/system/info", response_model=SystemInfo)
def system_info(services=Depends(get_services)) -> SystemInfo:
    settings = services.settings
    return SystemInfo(
        name="NEXUS AI",
        version=__version__,
        python=sys.version.split()[0],
        platform=f"{platform.system()} {platform.release()}",
        workspace=str(settings.home),
        database=str(settings.database_path),
        uptime_seconds=services.health()["uptime_seconds"],
        auth_enabled=settings.auth_enabled,
        provider_kinds=available_kinds(),
        allowed_roots=services.path_policy.describe(),
        command_execution=services.command_policy.describe(),
        limits={
            "max_concurrent_subtasks": settings.max_concurrent_subtasks,
            "task_timeout_s": settings.task_timeout_s,
            "subtask_timeout_s": settings.subtask_timeout_s,
            "max_task_attempts": settings.max_task_attempts,
            "rate_limit_per_minute": settings.rate_limit_per_minute,
        },
    )


@router.get("/system/overview")
def overview(services=Depends(get_services)) -> dict:
    return services.dashboard_overview()
