"""Plugin discovery.

Plugins are plain Python modules in a plugins directory. Each module must expose
``PLUGIN_API_VERSION = 1`` and a ``register(context)`` function. Plugins receive a
narrow context object, so they can add tools or provider adapters without
importing or modifying the core runtime. Plugin errors are contained: a broken
plugin is reported and skipped.
"""

from __future__ import annotations

import importlib.util
import inspect
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nexus.logging_setup import get_logger

logger = get_logger(__name__)
SUPPORTED_API_VERSIONS = {1}


@dataclass
class PluginContext:
    tools: Any
    services: Any
    metadata: dict[str, Any] = field(default_factory=dict)

    def register_tool(self, tool_class: type) -> None:
        self.tools.register(tool_class(self.services))

    def register_provider_adapter(self, kind: str, factory) -> None:
        from nexus.providers.factory import register_adapter

        register_adapter(kind, factory)


class PluginManager:
    def __init__(self, services: Any, plugin_dirs: list[Path]) -> None:
        self.services = services
        self.plugin_dirs = plugin_dirs
        self.loaded: dict[str, dict[str, Any]] = {}

    def discover(self) -> list[dict[str, Any]]:
        report: list[dict[str, Any]] = []
        for directory in self.plugin_dirs:
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.py")):
                if path.name.startswith("_"):
                    continue
                report.append(self._load(path))
        return report

    def _load(self, path: Path) -> dict[str, Any]:
        entry = {"name": path.stem, "path": str(path), "status": "failed", "error": None}
        try:
            spec = importlib.util.spec_from_file_location(f"nexus_plugin_{path.stem}", path)
            if spec is None or spec.loader is None:
                raise ImportError("Could not create module spec")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            api_version = getattr(module, "PLUGIN_API_VERSION", None)
            if api_version not in SUPPORTED_API_VERSIONS:
                raise ValueError(
                    f"Unsupported plugin API version {api_version!r}; supported: "
                    f"{sorted(SUPPORTED_API_VERSIONS)}"
                )
            register = getattr(module, "register", None)
            if not callable(register):
                raise ValueError("Plugin has no callable register(context)")
            context = PluginContext(tools=self.services.tools, services=self.services)
            if inspect.iscoroutinefunction(register):
                import asyncio

                asyncio.run(register(context))
            else:
                register(context)
            entry["status"] = "loaded"
            self.loaded[path.stem] = entry
            logger.info("loaded plugin %s", path.stem)
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            logger.warning("plugin %s failed to load: %s", path, exc)
        return entry

    def list_loaded(self) -> list[dict[str, Any]]:
        return list(self.loaded.values())
