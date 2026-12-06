"""Pydantic request/response schemas for the public API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

Mode = Literal[
    "balanced", "fast", "quality", "low_resource", "cost_efficient",
    "local_only", "cloud_only", "user_defined",
]


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorBody


class ProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    kind: Literal["ollama", "openai_compatible", "openai", "mock"]
    base_url: str = ""
    api_key: str | None = Field(default=None, description="Stored encrypted; never returned")
    enabled: bool = True
    timeout_s: float = Field(default=60.0, ge=1.0, le=600.0)
    cost_per_1k_input: float | None = Field(default=None, ge=0)
    cost_per_1k_output: float | None = Field(default=None, ge=0)
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _slug(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Provider name may contain letters, digits, '-' and '_' only")
        return cleaned


class ProviderUpdate(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    enabled: bool | None = None
    timeout_s: float | None = Field(default=None, ge=1.0, le=600.0)
    cost_per_1k_input: float | None = Field(default=None, ge=0)
    cost_per_1k_output: float | None = Field(default=None, ge=0)
    extra: dict[str, Any] | None = None


class ProviderOut(BaseModel):
    name: str
    kind: str
    base_url: str
    enabled: bool
    timeout_s: float
    last_status: str
    last_error: str | None = None
    last_checked: datetime | None = None
    has_api_key: bool
    api_key_hint: str
    cost_per_1k_input: float | None = None
    cost_per_1k_output: float | None = None
    model_count: int = 0
    created_at: datetime | None = None


class ModelOut(BaseModel):
    id: int
    provider: str
    name: str
    display_name: str
    capabilities: list[str]
    context_limit: int | None = None
    supports_streaming: bool
    supports_tools: bool
    params_billions: float | None = None
    availability: str
    capability_source: str = "declared"
    last_checked: datetime | None = None


class DiscoverRequest(BaseModel):
    provider: str


class CapabilityUpdate(BaseModel):
    capabilities: list[str] = Field(min_length=1)


class TaskCreate(BaseModel):
    request: str = Field(min_length=1, max_length=20_000)
    mode: Mode = "balanced"
    priority: int = Field(default=5, ge=1, le=10)
    constraints: dict[str, Any] = Field(default_factory=dict)
    wait: bool = Field(default=False, description="Block until execution finishes (SDK convenience)")

    @field_validator("mode", mode="before")
    @classmethod
    def _default_mode(cls, value: Any) -> Any:
        return value or "balanced"


class SubtaskOut(BaseModel):
    id: int
    key: str
    title: str
    capability: str
    depends_on: list[str] = Field(default_factory=list)
    status: str
    output: str | None = None
    error: str | None = None
    provider: str | None = None
    model: str | None = None
    attempts: int = 0
    duration_ms: float | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class TaskOut(BaseModel):
    id: str
    request: str
    category: str
    priority: int
    mode: str
    status: str
    output: str | None = None
    error: str | None = None
    plan: dict[str, Any] = Field(default_factory=dict)
    verification: dict[str, Any] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: float | None = None
    subtasks: list[SubtaskOut] = Field(default_factory=list)


class TaskList(BaseModel):
    items: list[TaskOut]
    limit: int
    offset: int


class EventOut(BaseModel):
    id: int | None = None
    type: str
    message: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class RoutingPolicyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    mode: Mode = "balanced"
    weights: dict[str, float] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class RoutingPreviewIn(BaseModel):
    capability: str
    mode: Mode = "balanced"
    constraints: dict[str, Any] = Field(default_factory=dict)
    weights: dict[str, float] | None = None


class MemoryCreate(BaseModel):
    title: str = Field(default="", max_length=300)
    content: str = Field(min_length=1, max_length=100_000)
    category: str = "user_knowledge"
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source: str = "user"
    provenance: str = ""
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    ttl_days: int | None = Field(default=None, ge=0, le=3650)


class MemoryImportIn(BaseModel):
    payload: str = Field(min_length=2)


class BenchmarkRunIn(BaseModel):
    suite: str = "core-v1"
    model_ids: list[int] | None = None
    category: str | None = None
    limit_models: int = Field(default=5, ge=1, le=50)


class ToolRunIn(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)


class SettingsUpdate(BaseModel):
    default_mode: Mode | None = None
    max_concurrent_subtasks: int | None = Field(default=None, ge=1, le=64)
    task_timeout_s: float | None = Field(default=None, ge=5, le=3600)
    subtask_timeout_s: float | None = Field(default=None, ge=5, le=3600)
    max_task_attempts: int | None = Field(default=None, ge=1, le=10)
    memory_default_ttl_days: int | None = Field(default=None, ge=0, le=3650)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = None
    restrict_provider_keys: bool | None = None


class SystemInfo(BaseModel):
    name: str
    version: str
    python: str
    platform: str
    workspace: str
    database: str
    uptime_seconds: float
    auth_enabled: bool
    provider_kinds: list[str]
    allowed_roots: list[str]
    command_execution: dict[str, Any]
    limits: dict[str, Any]
