from nexus.tools.base import Tool, ToolResult, ToolSpec
from nexus.tools.builtin import (
    CalculatorTool,
    FileMetadataTool,
    FileReadTool,
    JsonValidateTool,
    ProjectInspectTool,
    RunTestsTool,
    SearchFilesTool,
    TextStatsTool,
)
from nexus.tools.registry import ToolRegistry

BUILTIN_TOOLS = [
    CalculatorTool,
    JsonValidateTool,
    TextStatsTool,
    FileMetadataTool,
    FileReadTool,
    ProjectInspectTool,
    SearchFilesTool,
    RunTestsTool,
]

__all__ = [
    "BUILTIN_TOOLS",
    "CalculatorTool",
    "FileMetadataTool",
    "FileReadTool",
    "JsonValidateTool",
    "ProjectInspectTool",
    "RunTestsTool",
    "SearchFilesTool",
    "TextStatsTool",
    "Tool",
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
]
