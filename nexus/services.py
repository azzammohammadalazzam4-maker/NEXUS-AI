"""Service container: the composition root of NEXUS.

Everything the API, CLI and SDK use is assembled here. Keeping construction in
one place means tests can build an isolated instance with a temporary database
and no network access.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from nexus.benchmarks.engine import BenchmarkEngine
from nexus.config import Settings, load_settings
from nexus.core.capabilities import CapabilityRegistry
from nexus.core.planner import Planner
from nexus.core.router import CircuitBreaker, Router
from nexus.core.runtime import Runtime
from nexus.errors import NotFoundError, ProviderError
from nexus.events import EventBus
from nexus.intelligence.adaptation import AdaptiveFeedback
from nexus.intelligence.memory import MemoryEngine
from nexus.intelligence.verification import VerificationEngine
from nexus.logging_setup import configure_logging, get_logger
from nexus.plugins.manager import PluginManager
from nexus.providers.base import ChatResult, Provider
from nexus.providers.factory import build_provider
from nexus.resources.monitor import ResourceMonitor
from nexus.security.policies import CommandPolicy, PathPolicy
from nexus.security.secrets import SecretBox
from nexus.storage.database import Database
from nexus.storage.models import AuditLog, Provider as ProviderRow, RoutingPolicy
from nexus.tools import BUILTIN_TOOLS, ToolRegistry
from nexus.utils import redact, utcnow

logger = get_logger(__name__)


class Services:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings: Settings = settings or load_settings()
        configure_logging(self.settings.log_level, self.settings.log_json)
        self.db = Database(self.settings.database_path)
        self.secrets = SecretBox(self.settings.home, self.settings.secret_key)
        self.path_policy = PathPolicy(self.settings.resolved_allowed_roots)
        self.command_policy = CommandPolicy(
            self.settings.allowed_commands, self.settings.allow_command_execution
        )
        self.bus = EventBus()
        self.breakers = CircuitBreaker(
            self.settings.circuit_breaker_threshold, self.settings.circuit_breaker_cooldown_s
        )
        self.resources = ResourceMonitor(self.settings)
        self.capabilities = CapabilityRegistry(self)
        self.planner = Planner()
        self.router = Router(self)
        self.memory = MemoryEngine(self)
        self.verifier = VerificationEngine(self)
        self.benchmarks = BenchmarkEngine(self)
        self.feedback = AdaptiveFeedback(self)
        self.tools = ToolRegistry(self)
        for tool_class in BUILTIN_TOOLS:
            self.tools.register(tool_class(self))
        self.runtime = Runtime(self)
        self.plugins = PluginManager(self, [self.settings.home / "plugins"])
        self.started_at = utcnow()
        self.plugin_report: list[dict[str, Any]] = []
        self._started = False
        self.ensure_defaults()

    # ------------------------------------------------------------- lifecycle
    def ensure_defaults(self) -> None:
        with self.db.session() as session:
            if session.query(RoutingPolicy).count() == 0:
                session.add(
                    RoutingPolicy(
                        name="balanced-default",
                        mode="balanced",
                        weights=self.router.resolve_policy("balanced")["weights"],
                        constraints={},
                        is_default=True,
                    )
                )

    def startup(self) -> None:
        if self._started:
            return
        self._started = True
        self.plugin_report = self.plugins.discover()
        self.runtime.recover_interrupted()

    def shutdown(self) -> None:
        if not self._started:
            return
        self._started = False
        self.runtime.shutdown()
        self.db.dispose()

    # ---------------------------------------------------------------- audit
    def audit(
        self,
        action: str,
        *,
        actor: str = "system",
        target: str = "",
        outcome: str = "ok",
        detail: dict[str, Any] | None = None,
    ) -> None:
        try:
            with self.db.session() as session:
                session.add(
                    AuditLog(
                        action=action,
                        actor=actor,
                        target=target[:200],
                        outcome=outcome,
                        detail=detail or {},
                    )
                )
        except Exception as exc:  # audit failures must not break execution
            logger.warning("audit write failed: %s", exc)

    # ------------------------------------------------------------- providers
    def provider_row(self, name: str) -> ProviderRow:
        with self.db.session() as session:
            row = (
                session.query(ProviderRow).filter(ProviderRow.name == name).one_or_none()
            )
            if row is None:
                raise NotFoundError(f"Provider '{name}' not found")
            session.expunge(row)
            return row

    def provider_instance(self, name_or_row: str | ProviderRow) -> Provider | None:
        row = name_or_row if isinstance(name_or_row, ProviderRow) else None
        if row is None:
            with self.db.session() as session:
                row = session.query(ProviderRow).filter(ProviderRow.name == str(name_or_row)).one_or_none()
                if row is None:
                    return None
                session.expunge(row)
        api_key = self.secrets.decrypt(row.api_key_enc) if row.api_key_enc else ""
        return build_provider(
            row.kind,
            name=row.name,
            base_url=row.base_url,
            api_key=api_key,
            timeout_s=row.timeout_s,
            extra={**(row.extra or {})},
        )

    async def call_model(
        self,
        *,
        provider_name: str,
        model_name: str,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int | None = None,
        timeout_s: float | None = None,
        response_format: dict | None = None,
    ) -> ChatResult:
        provider = self.provider_instance(provider_name)
        if provider is None:
            raise ProviderError(f"Provider '{provider_name}' is not configured")
        return await provider.chat(
            messages,
            model=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
        )

    async def discover_models(self, provider_name: str, *, replace_missing: bool = True) -> dict[str, Any]:
        with self.db.session() as session:
            row = session.query(ProviderRow).filter(ProviderRow.name == provider_name).one_or_none()
            if row is None:
                raise NotFoundError(f"Provider '{provider_name}' not found")
            provider = self.provider_instance(row)
            assert provider is not None
            try:
                discovered = await provider.list_models()
                healthy, message = await provider.health()
            except Exception as exc:
                row.last_status = "error"
                row.last_error = redact(str(exc))
                row.last_checked = utcnow()
                raise
            row.last_status = "connected" if healthy else "error"
            row.last_error = None if healthy else redact(message)
            row.last_checked = utcnow()
            saved = self.capabilities.upsert_models(
                session, row, discovered, replace_missing=replace_missing
            )
            payload = [
                {
                    "id": model.id,
                    "name": model.name,
                    "capabilities": model.capabilities,
                    "availability": model.availability,
                }
                for model in saved
            ]
        self.audit("provider.discover", target=provider_name, detail={"models": len(payload)})
        return {"provider": provider_name, "discovered": len(payload), "models": payload}

    # -------------------------------------------------------------- overview
    def dashboard_overview(self) -> dict[str, Any]:
        from sqlalchemy import func

        from nexus.storage.models import Model, RoutingDecision, Subtask, Task

        with self.db.session() as session:
            counts = dict(
                session.query(Task.status, func.count(Task.id)).group_by(Task.status).all()
            )
            recent = session.query(Task).order_by(Task.created_at.desc()).limit(8).all()
            recent_payload = [
                {
                    "id": task.id,
                    "request": task.request[:160],
                    "status": task.status,
                    "category": task.category,
                    "created_at": task.created_at,
                    "duration_ms": task.duration_ms,
                }
                for task in recent
            ]
            routed = (
                session.query(RoutingDecision.model_name, func.count(RoutingDecision.id))
                .group_by(RoutingDecision.model_name)
                .all()
            )
            avg_duration = (
                session.query(func.avg(Task.duration_ms))
                .filter(Task.status == "completed")
                .scalar()
            )
            subtask_failures = (
                session.query(func.count(Subtask.id)).filter(Subtask.status == "failed").scalar()
            )
            providers_configured = session.query(func.count(ProviderRow.id)).scalar()
            models_registered = session.query(func.count(Model.id)).scalar()
        summary = self.capabilities.summary()
        return {
            "tasks": {
                "queued": counts.get("queued", 0),
                "running": counts.get("running", 0)
                + counts.get("planning", 0)
                + counts.get("verifying", 0),
                "completed": counts.get("completed", 0),
                "failed": counts.get("failed", 0),
                "cancelled": counts.get("cancelled", 0),
                "total": sum(counts.values()),
                "avg_duration_ms": round(float(avg_duration), 1) if avg_duration else None,
                "failed_subtasks": int(subtask_failures or 0),
            },
            "models": summary["models"],
            "providers": int(providers_configured or 0),
            "capabilities": summary["capabilities"],
            "recent_tasks": recent_payload,
            "routing": [{"model": name, "decisions": count} for name, count in routed],
            "resources": self.resources.snapshot(),
            "health": self.health(),
        }

    def health(self) -> dict[str, Any]:
        from sqlalchemy import func

        from nexus.storage.models import Model
        from nexus.version import __version__

        with self.db.session() as session:
            providers = session.query(func.count(ProviderRow.id)).scalar()
            models = session.query(func.count(Model.id)).scalar()
        return {
            "status": "ok",
            "database": "ok",
            "providers_configured": int(providers or 0),
            "models_registered": int(models or 0),
            "uptime_seconds": round((utcnow() - self.started_at).total_seconds(), 1),
            "auth_enabled": self.settings.auth_enabled,
            "version": __version__,
        }


def build_services(settings: Settings | dict[str, Any] | None = None) -> Services:
    if isinstance(settings, dict):
        settings = load_settings(**settings)
    services = Services(settings)
    services.startup()
    return services


def default_plugin_dir(settings: Settings) -> Path:
    return settings.home / "plugins"
