"""Configuration for NEXUS AI.

Settings are resolved from (highest priority first):
1. explicit constructor arguments (used by tests)
2. environment variables prefixed with ``NEXUS_`` (or a ``.env`` file)
3. defaults defined here

No network access is required or attempted while loading configuration.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NEXUS_", env_file=".env", extra="ignore")

    # --- runtime / storage -------------------------------------------------
    home: Path = Field(default_factory=lambda: Path.home() / ".nexus")
    db_path: Path | None = None
    log_level: str = "INFO"
    log_json: bool = False

    # --- API ---------------------------------------------------------------
    api_host: str = "127.0.0.1"
    api_port: int = 8788
    api_token: str = ""
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    max_request_bytes: int = 262_144
    rate_limit_per_minute: int = 240
    dashboard_dir: Path | None = None
    serve_dashboard: bool = True

    # --- execution ---------------------------------------------------------
    default_mode: str = "balanced"
    max_concurrent_subtasks: int = 4
    task_timeout_s: float = 300.0
    subtask_timeout_s: float = 120.0
    max_task_attempts: int = 2
    retry_backoff_s: float = 0.8
    provider_timeout_s: float = 60.0
    circuit_breaker_threshold: int = 3
    circuit_breaker_cooldown_s: float = 30.0

    # --- security ----------------------------------------------------------
    secret_key: str = ""
    allowed_roots: list[str] = Field(default_factory=list)
    allow_command_execution: bool = False
    allowed_commands: list[str] = Field(
        default_factory=lambda: ["python", "python3", "py", "pytest", "node", "npm", "git"]
    )
    memory_encryption: bool = False
    memory_default_ttl_days: int = 0  # 0 = never expire

    # --- resources ---------------------------------------------------------
    resource_limits_enabled: bool = True
    min_free_ram_gb: float = 1.0

    @field_validator("cors_origins", "allowed_roots", "allowed_commands", mode="before")
    @classmethod
    def _split_lists(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    # --- derived paths -----------------------------------------------------
    @property
    def database_path(self) -> Path:
        return Path(self.db_path) if self.db_path else self.home / "nexus.db"

    @property
    def resolved_allowed_roots(self) -> list[Path]:
        roots = [Path(p).expanduser().resolve() for p in self.allowed_roots]
        if not roots:
            roots = [self.home.resolve()]
        return roots

    @property
    def resolved_dashboard_dir(self) -> Path:
        if self.dashboard_dir:
            return Path(self.dashboard_dir)
        return PROJECT_ROOT / "dashboard" / "dist"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.api_token)

    def ensure_dirs(self) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)


def load_settings(**overrides: Any) -> Settings:
    settings = Settings(**overrides)
    settings.ensure_dirs()
    return settings
