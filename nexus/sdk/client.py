"""Python SDK for the NEXUS AI REST API.

Sync and async clients share the same surface. The sync client is the default so
the documented example works as written::

    from nexus import NexusClient
    client = NexusClient(base_url="http://localhost:8788")
    result = client.tasks.run("Summarize ...")
    print(result.output)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx


class NexusAPIError(Exception):
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        self.status_code = status_code
        self.code = error.get("code", "http_error")
        self.details = error.get("details", {})
        super().__init__(error.get("message", f"HTTP {status_code}"))


class NexusConnectionError(Exception):
    pass


@dataclass
class TaskResult:
    id: str
    status: str
    output: str | None
    error: str | None = None
    verification: dict[str, Any] = field(default_factory=dict)
    plan: dict[str, Any] = field(default_factory=dict)
    subtasks: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> TaskResult:
        return cls(
            id=payload.get("id", ""),
            status=payload.get("status", "unknown"),
            output=payload.get("output"),
            error=payload.get("error"),
            verification=payload.get("verification") or {},
            plan=payload.get("plan") or {},
            subtasks=payload.get("subtasks") or [],
            duration_ms=payload.get("duration_ms"),
            raw=payload,
        )


class TasksAPI:
    def __init__(self, transport: Any) -> None:
        self._t = transport

    def run(
        self,
        request: str,
        *,
        mode: str = "balanced",
        priority: int = 5,
        constraints: dict[str, Any] | None = None,
        wait: bool = True,
    ) -> TaskResult:
        payload = self._t.post(
            "/tasks",
            {
                "request": request,
                "mode": mode,
                "priority": priority,
                "constraints": constraints or {},
                "wait": wait,
            },
        )
        return TaskResult.from_payload(payload)

    def get(self, task_id: str) -> TaskResult:
        return TaskResult.from_payload(self._t.get(f"/tasks/{task_id}"))

    def wait(self, task_id: str, timeout_s: float = 120.0) -> TaskResult:
        return TaskResult.from_payload(
            self._t.get(f"/tasks/{task_id}/wait", params={"timeout_s": timeout_s})
        )

    def cancel(self, task_id: str) -> TaskResult:
        return TaskResult.from_payload(self._t.post(f"/tasks/{task_id}/cancel", {}))

    def list(self, *, status: str | None = None, limit: int = 50) -> list[TaskResult]:
        payload = self._t.get("/tasks", params={"status": status, "limit": limit})
        return [TaskResult.from_payload(item) for item in payload.get("items", [])]

    def events(self, task_id: str) -> list[dict[str, Any]]:
        return self._t.get(f"/tasks/{task_id}/events").get("items", []) or self._t.get(
            f"/tasks/{task_id}/events"
        )


class SyncTransport:
    def __init__(self, base_url: str, api_key: str = "", timeout: float = 300.0) -> None:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._client = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)

    def _handle(self, response: httpx.Response) -> Any:
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {"error": {"code": "http_error", "message": response.text[:300]}}
            raise NexusAPIError(response.status_code, payload)
        if response.status_code == 204:
            return {}
        return response.json()

    def get(self, path: str, params: dict | None = None) -> Any:
        try:
            return self._handle(self._client.get(path, params=params))
        except httpx.HTTPError as exc:
            raise NexusConnectionError(f"Cannot reach NEXUS at {self._client.base_url}: {exc}") from exc

    def post(self, path: str, payload: dict | None = None) -> Any:
        try:
            return self._handle(self._client.post(path, json=payload or {}))
        except httpx.HTTPError as exc:
            raise NexusConnectionError(f"Cannot reach NEXUS at {self._client.base_url}: {exc}") from exc

    def put(self, path: str, payload: dict) -> Any:
        try:
            return self._handle(self._client.put(path, json=payload))
        except httpx.HTTPError as exc:
            raise NexusConnectionError(f"Cannot reach NEXUS: {exc}") from exc

    def patch(self, path: str, payload: dict) -> Any:
        try:
            return self._handle(self._client.patch(path, json=payload))
        except httpx.HTTPError as exc:
            raise NexusConnectionError(f"Cannot reach NEXUS: {exc}") from exc

    def delete(self, path: str) -> Any:
        try:
            return self._handle(self._client.delete(path))
        except httpx.HTTPError as exc:
            raise NexusConnectionError(f"Cannot reach NEXUS: {exc}") from exc


class NexusClient:
    def __init__(self, base_url: str = "http://localhost:8788", api_key: str = "", timeout: float = 300.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._t = SyncTransport(self.base_url, api_key=api_key, timeout=timeout)
        self.tasks = TasksAPI(self._t)

    # ------------------------------------------------------------- system
    def health(self) -> dict[str, Any]:
        return self._t.get("/health")

    def info(self) -> dict[str, Any]:
        return self._t.get("/system/info")

    def overview(self) -> dict[str, Any]:
        return self._t.get("/system/overview")

    def metrics(self) -> dict[str, Any]:
        return self._t.get("/metrics")

    # ---------------------------------------------------------- providers
    def providers(self) -> list[dict[str, Any]]:
        return self._t.get("/providers")

    def add_provider(
        self,
        name: str,
        kind: str,
        *,
        base_url: str = "",
        api_key: str = "",
        timeout_s: float = 60.0,
        cost_per_1k_input: float | None = None,
        cost_per_1k_output: float | None = None,
    ) -> dict[str, Any]:
        return self._t.post(
            "/providers",
            {
                "name": name,
                "kind": kind,
                "base_url": base_url,
                "api_key": api_key or None,
                "timeout_s": timeout_s,
                "cost_per_1k_input": cost_per_1k_input,
                "cost_per_1k_output": cost_per_1k_output,
            },
        )

    def test_provider(self, name: str) -> dict[str, Any]:
        return self._t.post(f"/providers/{name}/test", {})

    def discover_models(self, provider: str) -> dict[str, Any]:
        return self._t.post("/models/discover", {"provider": provider})

    def models(self) -> list[dict[str, Any]]:
        return self._t.get("/models")

    # --------------------------------------------------------------- memory
    def search_memory(self, query: str, *, semantic: bool = False) -> dict[str, Any]:
        return self._t.get("/memory/search", params={"q": query, "semantic": semantic})

    def add_memory(self, content: str, *, title: str = "", category: str = "user_knowledge") -> dict[str, Any]:
        return self._t.post("/memory", {"content": content, "title": title, "category": category})

    # ---------------------------------------------------------- benchmarks
    def run_benchmark(self, suite: str = "core-v1", *, category: str | None = None) -> dict[str, Any]:
        return self._t.post("/benchmarks/run", {"suite": suite, "category": category})

    def benchmark_results(self) -> dict[str, Any]:
        return self._t.get("/benchmarks/results")

    # ------------------------------------------------------------- routing
    def routing_modes(self) -> list[dict[str, Any]]:
        return self._t.get("/routing/modes")

    def preview_routing(self, capability: str, mode: str = "balanced") -> dict[str, Any]:
        return self._t.post("/routing/preview", {"capability": capability, "mode": mode})

    def close(self) -> None:
        self._t._client.close()

    def __enter__(self) -> NexusClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class AsyncTasksAPI:
    def __init__(self, transport: Any) -> None:
        self._t = transport

    async def run(self, request: str, *, mode: str = "balanced", wait: bool = True) -> TaskResult:
        payload = await self._t.post(
            "/tasks", {"request": request, "mode": mode, "wait": wait}
        )
        return TaskResult.from_payload(payload)

    async def get(self, task_id: str) -> TaskResult:
        return TaskResult.from_payload(await self._t.get(f"/tasks/{task_id}"))

    async def cancel(self, task_id: str) -> TaskResult:
        return TaskResult.from_payload(await self._t.post(f"/tasks/{task_id}/cancel", {}))


class AsyncNexusClient:
    def __init__(self, base_url: str = "http://localhost:8788", api_key: str = "", timeout: float = 300.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=timeout,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        )
        self.tasks = AsyncTasksAPI(self)

    async def _handle(self, response: httpx.Response) -> Any:
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {"error": {"code": "http_error", "message": response.text[:300]}}
            raise NexusAPIError(response.status_code, payload)
        if response.status_code == 204:
            return {}
        return response.json()

    async def get(self, path: str, params: dict | None = None) -> Any:
        return await self._handle(await self._client.get(path, params=params))

    async def post(self, path: str, payload: dict | None = None) -> Any:
        return await self._handle(await self._client.post(path, json=payload or {}))

    async def health(self) -> dict[str, Any]:
        return await self.get("/health")

    async def memory(self) -> dict[str, Any]:
        return await self.get("/memory")

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> AsyncNexusClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()


__all__ = ["AsyncNexusClient", "NexusAPIError", "NexusClient", "NexusConnectionError", "TaskResult"]
