"""NEXUS error hierarchy. Every error carries a stable machine-readable code."""

from __future__ import annotations


class NexusError(Exception):
    code = "nexus_error"
    status_code = 500

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class ConfigError(NexusError):
    code = "config_error"
    status_code = 400


class NotFoundError(NexusError):
    code = "not_found"
    status_code = 404


class ValidationFailure(NexusError):
    code = "validation_error"
    status_code = 422


class PolicyError(NexusError):
    code = "policy_violation"
    status_code = 403


class ProviderError(NexusError):
    code = "provider_error"
    status_code = 502


class ProviderUnavailable(ProviderError):
    code = "provider_unavailable"
    status_code = 503


class NoRouteAvailable(NexusError):
    code = "no_route_available"
    status_code = 409


class TaskCancelled(NexusError):
    code = "task_cancelled"
    status_code = 409


class RateLimited(NexusError):
    code = "rate_limited"
    status_code = 429
