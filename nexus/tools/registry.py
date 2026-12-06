"""Tool registry: registration, discovery, and permission-checked invocation."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from nexus.errors import NotFoundError
from nexus.tools.base import Tool, ToolResult, ToolSpec

if TYPE_CHECKING:
    from nexus.services import Services


class ToolRegistry:
    def __init__(self, services: Services) -> None:
        self.services = services
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if not tool.id:
            raise ValueError("Tool must declare an id")
        self._tools[tool.id] = tool

    def unregister(self, tool_id: str) -> None:
        self._tools.pop(tool_id, None)

    def get(self, tool_id: str) -> Tool:
        if tool_id not in self._tools:
            raise NotFoundError(f"Unknown tool '{tool_id}'", details={"available": sorted(self._tools)})
        return self._tools[tool_id]

    def list(self) -> list[dict[str, Any]]:
        return [tool.spec().to_dict() for tool in self._tools.values()]

    def specs(self) -> list[ToolSpec]:
        return [tool.spec() for tool in self._tools.values()]

    def granted(self, tool_id: str, permissions: list[str] | None = None) -> bool:
        spec = self.get(tool_id).spec()
        if not spec.permissions:
            return True
        if permissions is None:
            return True
        return set(spec.permissions).issubset(set(permissions))

    async def execute(self, tool_id: str, args: dict[str, Any] | None = None) -> ToolResult:
        tool = self.get(tool_id)
        self.services.audit("tool.execute", target=tool_id, detail={"arguments": list((args or {}).keys())})
        return await tool.execute(args)
