"""FastAPI application factory."""

from __future__ import annotations

import time
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from nexus.api.routes import benchmarks, health, memory, models, providers, routing, system, tasks
from nexus.config import Settings, load_settings
from nexus.errors import NexusError, RateLimited
from nexus.logging_setup import get_logger
from nexus.services import Services
from nexus.utils import redact_obj
from nexus.version import __version__

logger = get_logger(__name__)
API_PREFIX = "/api/v1"


class RateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = max(1, per_minute)
        self.hits: dict[str, deque] = {}

    def check(self, key: str) -> bool:
        now = time.monotonic()
        window = self.hits.setdefault(key, deque())
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= self.per_minute:
            return False
        window.append(now)
        return True


def create_app(
    settings: Settings | None = None,
    *,
    services: Services | None = None,
    manage_lifecycle: bool | None = None,
) -> FastAPI:
    settings = settings or (services.settings if services else load_settings())
    if services is None:
        services = Services(settings)
    lifecycle = not services._started if manage_lifecycle is None else manage_lifecycle

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if lifecycle:
            services.startup()
        logger.info("NEXUS AI API ready on %s:%s", settings.api_host, settings.api_port)
        yield
        if lifecycle:
            services.shutdown()

    app = FastAPI(
        title="NEXUS AI",
        description=(
            "Open-source model orchestration infrastructure. "
            "Documentation: /api/v1/openapi.json and the Web dashboard at /."
        ),
        version=__version__,
        lifespan=lifespan,
    )
    app.state.services = services
    limiter = RateLimiter(settings.rate_limit_per_minute)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins or ["http://localhost:5173"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path.startswith(API_PREFIX):
            content_length = request.headers.get("content-length")
            if content_length and int(content_length) > settings.max_request_bytes:
                return JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "payload_too_large",
                            "message": f"Request body exceeds {settings.max_request_bytes} bytes",
                            "details": {},
                        }
                    },
                )
            client = request.client.host if request.client else "local"
            if not limiter.check(client):
                return JSONResponse(
                    status_code=429,
                    content={
                        "error": {
                            "code": "rate_limited",
                            "message": "Too many requests; slow down and retry",
                            "details": {"limit_per_minute": settings.rate_limit_per_minute},
                        }
                    },
                )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.exception_handler(NexusError)
    async def nexus_error_handler(request: Request, exc: NexusError):
        if isinstance(exc, RateLimited):
            logger.warning("rate limited request to %s", request.url.path)
        return JSONResponse(status_code=exc.status_code, content=redact_obj(exc.to_dict()))

    @app.exception_handler(Exception)
    async def unexpected_handler(request: Request, exc: Exception):
        logger.exception("unhandled API error on %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected error occurred. See server logs for details.",
                    "details": {"type": type(exc).__name__},
                }
            },
        )

    for router_module in (health, providers, models, tasks, routing, memory, benchmarks, system):
        app.include_router(router_module.router, prefix=API_PREFIX)

    dashboard_dir = settings.resolved_dashboard_dir
    index_file = dashboard_dir / "index.html"
    if settings.serve_dashboard and index_file.exists():
        assets = dashboard_dir / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")
        app.mount("/", StaticFiles(directory=str(dashboard_dir), html=True), name="dashboard")
    else:

        @app.get("/", include_in_schema=False)
        def root() -> dict:
            return {
                "name": "NEXUS AI",
                "version": __version__,
                "api": f"{API_PREFIX}",
                "docs": "/docs",
                "dashboard": "not built; run `npm --prefix dashboard install && npm --prefix dashboard run build`",
            }

    return app


app = create_app() if __name__ == "__main__" else None
