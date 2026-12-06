"""Tool framework.

Tools are the only way NEXUS touches the outside world. Every tool declares its
schemas, the permissions it needs, and a timeout. Execution is always mediated
by the security layer: filesystem tools go through ``PathPolicy`` and command
tools through ``CommandPolicy``.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from nexus.errors import NexusError, PolicyError, ValidationFailure


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None
    duration_ms: float = 0.0


@dataclass
class ToolSpec:
    id: str
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] = field(default_factory=dict)
    permissions: list[str] = field(default_factory=list)
    timeout_s: float = 20.0
    dangerous: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "permissions": self.permissions,
            "timeout_s": self.timeout_s,
            "dangerous": self.dangerous,
        }


class Tool(ABC):
    id = "tool"
    name = "Tool"
    description = ""
    permissions: list[str] = []
    timeout_s = 20.0
    input_schema: dict[str, Any] = {"type": "object", "properties": {}}

    def __init__(self, services) -> None:
        self.services = services

    def spec(self) -> ToolSpec:
        return ToolSpec(
            id=self.id,
            name=self.name,
            description=self.description,
            input_schema=self.input_schema,
            permissions=self.permissions,
            timeout_s=self.timeout_s,
            dangerous=bool(getattr(self, "dangerous", False)),
        )

    def validate(self, args: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(args, dict):
            raise ValidationFailure("Tool arguments must be an object")
        schema = self.input_schema or {}
        for key in schema.get("required", []):
            if key not in args:
                raise ValidationFailure(f"Missing required argument '{key}'")
        for key, definition in (schema.get("properties") or {}).items():
            if key not in args:
                continue
            expected = definition.get("type")
            value = args[key]
            if expected == "string" and not isinstance(value, str):
                raise ValidationFailure(f"Argument '{key}' must be a string")
            if expected == "integer" and not isinstance(value, int):
                raise ValidationFailure(f"Argument '{key}' must be an integer")
            if expected == "array" and not isinstance(value, list):
                raise ValidationFailure(f"Argument '{key}' must be an array")
            if expected == "boolean" and not isinstance(value, bool):
                raise ValidationFailure(f"Argument '{key}' must be a boolean")
        return args

    @abstractmethod
    async def run(self, args: dict[str, Any]) -> Any: ...

    async def execute(self, args: dict[str, Any] | None = None) -> ToolResult:
        started = time.perf_counter()
        try:
            validated = self.validate(args or {})
            data = await self.run(validated)
            return ToolResult(ok=True, data=data, duration_ms=round((time.perf_counter() - started) * 1000, 2))
        except NexusError as exc:
            return ToolResult(
                ok=False,
                error=f"{exc.code}: {exc.message}",
                data={"details": exc.details} if exc.details else None,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )
        except PolicyError as exc:  # pragma: no cover - PolicyError is a NexusError
            return ToolResult(ok=False, error=f"policy_violation: {exc}", duration_ms=0.0)
        except Exception as exc:  # never let a tool crash the runtime
            return ToolResult(
                ok=False,
                error=f"tool_error: {type(exc).__name__}: {exc}",
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )
