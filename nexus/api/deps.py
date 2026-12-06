"""API dependencies: service access and bearer-token authentication."""

from __future__ import annotations

import secrets

from fastapi import Depends, Header, Request

from nexus.errors import NexusError
from nexus.services import Services


class Unauthorized(NexusError):
    code = "unauthorized"
    status_code = 401


def get_services(request: Request) -> Services:
    return request.app.state.services


def require_auth(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    token: str | None = None,
) -> None:
    services: Services = request.app.state.services
    expected = services.settings.api_token
    if not expected:
        return  # authentication is opt-in for loopback development
    provided = x_api_key or token
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    if not provided or not secrets.compare_digest(provided, expected):
        raise Unauthorized("Invalid or missing API credentials")


Auth = Depends(require_auth)
ServicesDep = Depends(get_services)
