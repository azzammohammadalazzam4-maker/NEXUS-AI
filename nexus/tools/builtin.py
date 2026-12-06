"""Built-in safe tools.

No unrestricted shell is exposed. The test runner is disabled unless the operator
enables command execution and configures a workspace inside the allowed roots.
"""

from __future__ import annotations

import ast
import json
import math
import operator
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from nexus.errors import PolicyError, ValidationFailure
from nexus.tools.base import Tool
from nexus.utils import content_hash, human_bytes

_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "log": math.log,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
            raise ValidationFailure("Exponent too large")
        return _BINARY_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS:
        if node.keywords:
            raise ValidationFailure("Keyword arguments are not supported")
        return float(_FUNCTIONS[node.func.id](*[_eval_node(arg) for arg in node.args]))
    raise ValidationFailure("Expression contains unsupported syntax")


class CalculatorTool(Tool):
    id = "calculator"
    name = "Calculator"
    description = "Evaluate an arithmetic expression safely (no attribute access, no calls outside a fixed math whitelist)."
    permissions = ["compute"]
    input_schema = {
        "type": "object",
        "properties": {"expression": {"type": "string"}},
        "required": ["expression"],
    }

    async def run(self, args: dict[str, Any]) -> Any:
        expression = args["expression"].strip()
        if len(expression) > 500:
            raise ValidationFailure("Expression is too long")
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ValidationFailure(f"Invalid expression: {exc.msg}") from exc
        value = _eval_node(tree)
        return {"expression": expression, "result": value}


class JsonValidateTool(Tool):
    id = "json_validate"
    name = "JSON validator"
    description = "Validate JSON text and report structural information."
    permissions = ["compute"]
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }

    async def run(self, args: dict[str, Any]) -> Any:
        try:
            value = json.loads(args["text"])
        except json.JSONDecodeError as exc:
            return {"valid": False, "error": exc.msg, "line": exc.lineno, "column": exc.colno}
        return {"valid": True, "type": type(value).__name__, "size": len(args["text"])}


class TextStatsTool(Tool):
    id = "text_stats"
    name = "Text analysis"
    description = "Count words, characters, lines and estimate reading time."
    permissions = ["compute"]
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }

    async def run(self, args: dict[str, Any]) -> Any:
        text = args["text"]
        words = len(text.split())
        return {
            "characters": len(text),
            "words": words,
            "lines": len(text.splitlines()) or 1,
            "reading_time_seconds": round(words / 200 * 60, 1),
            "contains_arabic": bool(re.search(r"[\u0600-\u06FF]", text)),
            "sha256": content_hash(text),
        }


class FileMetadataTool(Tool):
    id = "file_metadata"
    name = "File metadata"
    description = "Read metadata for a file inside the allowed roots (no content is returned)."
    permissions = ["filesystem.read"]
    input_schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    }

    async def run(self, args: dict[str, Any]) -> Any:
        path = self.services.path_policy.check(args["path"])
        if not path.exists():
            raise ValidationFailure(f"Path does not exist: {args['path']}")
        stat = path.stat()
        return {
            "path": str(path),
            "is_file": path.is_file(),
            "is_dir": path.is_dir(),
            "size_bytes": stat.st_size,
            "size_human": human_bytes(stat.st_size),
            "modified_at": stat.st_mtime,
            "suffix": path.suffix,
        }


class FileReadTool(Tool):
    id = "file_read"
    name = "Read file"
    description = "Read a UTF-8 text file inside the allowed roots, with a size limit."
    permissions = ["filesystem.read"]
    input_schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}, "max_bytes": {"type": "integer"}},
        "required": ["path"],
    }

    async def run(self, args: dict[str, Any]) -> Any:
        path = self.services.path_policy.check(args["path"])
        if not path.is_file():
            raise ValidationFailure("Path is not a regular file")
        limit = min(int(args.get("max_bytes") or 64_000), 1_000_000)
        if path.stat().st_size > limit:
            raise ValidationFailure(
                f"File exceeds the {limit} byte limit; pass a larger max_bytes explicitly"
            )
        data = path.read_bytes()
        if b"\x00" in data[:2048]:
            raise ValidationFailure("File appears to be binary")
        text = data.decode("utf-8", errors="replace")
        return {"path": str(path), "bytes": len(data), "content": text, "sha256": content_hash(text)}


class ProjectInspectTool(Tool):
    id = "project_inspect"
    name = "Project inspection"
    description = "List a directory tree inside the allowed roots with file sizes, ignoring heavy folders."
    permissions = ["filesystem.read"]
    input_schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}, "max_entries": {"type": "integer"}},
        "required": ["path"],
    }
    IGNORED = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next"}

    async def run(self, args: dict[str, Any]) -> Any:
        root = self.services.path_policy.check(args["path"])
        if not root.is_dir():
            raise ValidationFailure("Path is not a directory")
        max_entries = min(int(args.get("max_entries") or 300), 2000)
        entries: list[dict[str, Any]] = []
        stack = [root]
        while stack and len(entries) < max_entries:
            current = stack.pop()
            try:
                children = sorted(current.iterdir(), key=lambda p: (p.is_file(), p.name))
            except OSError as exc:
                entries.append({"path": str(current), "error": str(exc)})
                continue
            for child in children:
                if child.name in self.IGNORED or child.name.startswith(".~"):
                    continue
                try:
                    size = child.stat().st_size
                except OSError:
                    size = 0
                entries.append(
                    {
                        "path": child.relative_to(root).as_posix(),
                        "type": "dir" if child.is_dir() else "file",
                        "size_bytes": size,
                    }
                )
                if child.is_dir():
                    stack.append(child)
                if len(entries) >= max_entries:
                    break
        return {"root": str(root), "entries": entries, "truncated": len(entries) >= max_entries}


class SearchFilesTool(Tool):
    id = "search_files"
    name = "Search files"
    description = "Search text inside authorized directories with a regular expression or literal query."
    permissions = ["filesystem.read"]
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "query": {"type": "string"},
            "max_results": {"type": "integer"},
        },
        "required": ["path", "query"],
    }
    IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build"}
    TEXT_SUFFIXES = {
        ".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".md", ".txt", ".toml", ".yaml", ".yml",
        ".css", ".html", ".sql", ".cfg", ".ini", ".env.example", ".sh",
    }

    async def run(self, args: dict[str, Any]) -> Any:
        root = self.services.path_policy.check(args["path"])
        query = args["query"]
        if not query:
            raise ValidationFailure("Query must not be empty")
        pattern = re.compile(query, re.IGNORECASE)
        max_results = min(int(args.get("max_results") or 50), 500)
        matches: list[dict[str, Any]] = []
        scanned = 0
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in self.IGNORED_DIRS]
            for filename in filenames:
                path = Path(dirpath) / filename
                if path.suffix.lower() not in self.TEXT_SUFFIXES:
                    continue
                try:
                    if path.stat().st_size > 500_000:
                        continue
                    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    continue
                scanned += 1
                for number, line in enumerate(lines, start=1):
                    if pattern.search(line):
                        matches.append(
                            {
                                "path": path.relative_to(root).as_posix(),
                                "line": number,
                                "text": line.strip()[:300],
                            }
                        )
                        if len(matches) >= max_results:
                            return {"matches": matches, "scanned_files": scanned, "truncated": True}
        return {"matches": matches, "scanned_files": scanned, "truncated": False}


class RunTestsTool(Tool):
    id = "run_tests"
    name = "Run tests"
    description = (
        "Run a test command (pytest/npm/node/python) inside a configured workspace. "
        "Requires command execution to be enabled by the operator."
    )
    permissions = ["process.execute"]
    dangerous = True
    timeout_s = 120.0
    input_schema = {
        "type": "object",
        "properties": {
            "workspace": {"type": "string"},
            "command": {"type": "array"},
        },
        "required": ["workspace", "command"],
    }

    async def run(self, args: dict[str, Any]) -> Any:
        workspace = self.services.path_policy.check(args["workspace"])
        if not workspace.is_dir():
            raise ValidationFailure("Workspace is not a directory")
        argv = [str(part) for part in args["command"]]
        argv = self.services.command_policy.validate(argv)
        try:
            completed = subprocess.run(
                argv,
                cwd=workspace,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValidationFailure(f"Command timed out after {self.timeout_s}s") from exc
        except OSError as exc:
            raise PolicyError(f"Command could not be started: {exc}") from exc
        return {
            "argv": argv,
            "cwd": str(workspace),
            "exit_code": completed.returncode,
            "stdout": completed.stdout[-8000:],
            "stderr": completed.stderr[-4000:],
            "python": sys.version.split()[0],
        }
