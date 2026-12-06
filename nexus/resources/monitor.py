"""Resource monitoring.

Reports only values the operating system actually provides. GPU detection is
best-effort: if no supported tool is available the field is ``None`` and the UI
shows "unknown" rather than a fabricated number.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import psutil

from nexus.logging_setup import get_logger

logger = get_logger(__name__)


class ResourceMonitor:
    def __init__(self, settings) -> None:
        self.settings = settings
        self._gpu_cache: dict[str, Any] | None = None

    def snapshot(self) -> dict[str, Any]:
        memory = psutil.virtual_memory()
        disk = shutil.disk_usage(str(Path.home().anchor or "/"))
        data: dict[str, Any] = {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "cpu_count": psutil.cpu_count(logical=True),
            "ram_total_gb": round(memory.total / 1024**3, 2),
            "ram_available_gb": round(memory.available / 1024**3, 2),
            "ram_percent": memory.percent,
            "disk_total_gb": round(disk.total / 1024**3, 2),
            "disk_free_gb": round(disk.free / 1024**3, 2),
            "gpu": self.gpu_info(),
        }
        return data

    def gpu_info(self) -> dict[str, Any] | None:
        if self._gpu_cache is not None:
            return self._gpu_cache
        info: dict[str, Any] | None = None
        if sys.platform == "win32":
            try:
                result = subprocess.run(
                    [
                        "nvidia-smi",
                        "--query-gpu=name,memory.total,memory.used",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=4,
                    check=False,
                )
                if result.returncode == 0 and result.stdout.strip():
                    line = result.stdout.strip().splitlines()[0]
                    name, total, used = [part.strip() for part in line.split(",")]
                    info = {
                        "name": name,
                        "vram_total_mb": float(total),
                        "vram_used_mb": float(used),
                        "source": "nvidia-smi",
                    }
            except (OSError, ValueError, subprocess.SubprocessError):
                info = None
        self._gpu_cache = info
        return info

    def fits(self, required_gb: float) -> bool:
        available = psutil.virtual_memory().available / 1024**3
        return available - self.settings.min_free_ram_gb >= required_gb

    def summary(self) -> dict[str, Any]:
        snapshot = self.snapshot()
        return {
            "cpu_percent": snapshot["cpu_percent"],
            "ram_available_gb": snapshot["ram_available_gb"],
            "ram_total_gb": snapshot["ram_total_gb"],
            "gpu_available": snapshot["gpu"] is not None,
            "limits_enabled": self.settings.resource_limits_enabled,
        }
