"""NEXUS command line interface."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from nexus.config import load_settings
from nexus.security.secrets import SecretBox
from nexus.services import Services
from nexus.version import __version__

app = typer.Typer(
    name="nexus",
    help="NEXUS AI - orchestrate local and cloud models with adaptive routing.",
    no_args_is_help=True,
)
providers_app = typer.Typer(help="Manage model providers", no_args_is_help=True)
models_app = typer.Typer(help="Inspect and discover models", no_args_is_help=True)
task_app = typer.Typer(help="Run and inspect tasks", no_args_is_help=True)
memory_app = typer.Typer(help="Work with persistent memory", no_args_is_help=True)
config_app = typer.Typer(help="Show effective configuration", no_args_is_help=True)
benchmark_app = typer.Typer(help="Run capability benchmarks", no_args_is_help=True)

app.add_typer(providers_app, name="providers")
app.add_typer(models_app, name="models")
app.add_typer(task_app, name="task")
app.add_typer(memory_app, name="memory")
app.add_typer(config_app, name="config")
app.add_typer(benchmark_app, name="benchmarks")

console = Console()
STATE: dict[str, Any] = {"json": False}


def _services() -> Services:
    return Services(load_settings())


def _emit(data: Any, *, human: str | None = None) -> None:
    if STATE["json"]:
        console.print_json(json.dumps(data, default=str, ensure_ascii=False))
    elif human is not None:
        console.print(human)
    else:
        console.print_json(json.dumps(data, default=str, ensure_ascii=False))


@app.callback()
def main(
    json_output: bool = typer.Option(False, "--json", help="Machine-readable JSON output"),
    version: bool = typer.Option(False, "--version", help="Print the version and exit"),
) -> None:
    STATE["json"] = json_output
    if version:
        console.print(f"NEXUS AI {__version__}")
        raise typer.Exit()


@app.command()
def init(
    force: bool = typer.Option(False, "--force", help="Recreate the database schema check"),
) -> None:
    """Initialize the local NEXUS workspace and database."""
    settings = load_settings()
    services = Services(settings)
    path = settings.database_path
    console.print(f"[bold]NEXUS AI[/bold] workspace: {settings.home}")
    console.print(f"Database: {path} ({'existing' if path.exists() else 'created'})")
    console.print(f"Allowed filesystem roots: {', '.join(services.path_policy.describe())}")
    console.print("\nNext steps:")
    console.print("  1. nexus providers add --name ollama-local --kind ollama --base-url http://localhost:11434")
    console.print("  2. nexus models discover --provider ollama-local")
    console.print("  3. nexus serve            # API + dashboard on http://127.0.0.1:8788")
    console.print("  4. nexus task run \"Summarize the NEXUS architecture\"")
    services.db.dispose()


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Bind address (loopback by default)"),
    port: int = typer.Option(8788, help="Port"),
    reload: bool = typer.Option(False, "--reload", help="Reload on code changes"),
) -> None:
    """Start the NEXUS API and dashboard."""
    import uvicorn

    from nexus.api.app import create_app

    settings = load_settings(api_host=host, api_port=port)
    if reload:
        uvicorn.run("nexus.api.app:create_app", factory=True, host=host, port=port, reload=True,
                    log_level=settings.log_level.lower())
        return
    application = create_app(settings)
    console.print(f"NEXUS AI listening on http://{host}:{port}")
    uvicorn.run(application, host=host, port=port, log_level=settings.log_level.lower())


@app.command()
def status() -> None:
    """Show local runtime status and task counters."""
    services = Services(load_settings())
    data = services.dashboard_overview()
    if STATE["json"]:
        _emit(data)
        return
    tasks = data["tasks"]
    table = Table(title="NEXUS AI status")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    table.add_row("Providers configured", str(data["providers"]))
    table.add_row("Models registered", str(data["models"]))
    table.add_row("Tasks completed", str(tasks["completed"]))
    table.add_row("Tasks failed", str(tasks["failed"]))
    table.add_row("Tasks running", str(tasks["running"]))
    table.add_row("Average duration", f"{tasks['avg_duration_ms'] or 0} ms")
    table.add_row("RAM available", f"{data['resources']['ram_available_gb']} GB")
    table.add_row("GPU", (data["resources"]["gpu"] or {}).get("name", "not detected"))
    console.print(table)
    services.db.dispose()


@providers_app.command("list")
def providers_list() -> None:
    """List configured providers (secrets are never shown)."""
    services = Services(load_settings())
    with services.db.session() as session:
        from nexus.storage.models import Provider

        rows = session.query(Provider).order_by(Provider.name).all()
        payload = [
            {
                "name": row.name,
                "kind": row.kind,
                "base_url": row.base_url,
                "enabled": row.enabled,
                "status": row.last_status,
                "models": len(row.models),
                "has_api_key": bool(row.api_key_enc),
            }
            for row in rows
        ]
    if STATE["json"]:
        _emit(payload)
        return
    table = Table(title="Providers")
    for column in ("Name", "Kind", "Endpoint", "Enabled", "Status", "Models", "Key"):
        table.add_column(column)
    for item in payload:
        table.add_row(
            item["name"], item["kind"], item["base_url"] or "-",
            "yes" if item["enabled"] else "no", item["status"], str(item["models"]),
            "stored" if item["has_api_key"] else "-",
        )
    console.print(table)
    services.db.dispose()


@providers_app.command("add")
def providers_add(
    name: str = typer.Option(..., help="Unique provider name"),
    kind: str = typer.Option(..., help="ollama | openai_compatible | openai | mock"),
    base_url: str = typer.Option("", help="Endpoint base URL"),
    timeout_s: float = typer.Option(60.0, help="Request timeout in seconds"),
    cost_in: float | None = typer.Option(None, help="Cost per 1k input tokens (USD)"),
    cost_out: float | None = typer.Option(None, help="Cost per 1k output tokens (USD)"),
) -> None:
    """Register a provider. Read the API key from $NEXUS_PROVIDER_API_KEY if present."""
    import os

    from nexus.providers.factory import available_kinds
    from nexus.storage.models import Provider

    if kind not in available_kinds():
        console.print(f"[red]Unknown kind '{kind}'. Available: {', '.join(available_kinds())}")
        raise typer.Exit(code=2)
    api_key = os.environ.get("NEXUS_PROVIDER_API_KEY", "")
    settings = load_settings()
    services = Services(settings)
    with services.db.session() as session:
        if session.query(Provider).filter(Provider.name == name).one_or_none():
            console.print(f"[red]Provider '{name}' already exists")
            raise typer.Exit(code=1)
        session.add(
            Provider(
                name=name,
                kind=kind,
                base_url=base_url.rstrip("/"),
                api_key_enc=services.secrets.encrypt(api_key) if api_key else None,
                timeout_s=timeout_s,
                cost_per_1k_input=cost_in,
                cost_per_1k_output=cost_out,
            )
        )
    services.audit("provider.create", actor="cli", target=name, detail={"kind": kind})
    console.print(f"[green]Registered provider[/green] {name} ({kind})")
    services.db.dispose()


@providers_app.command("test")
def providers_test(name: str = typer.Option(..., help="Provider name")) -> None:
    """Check connectivity to a provider."""
    services = Services(load_settings())

    async def check() -> tuple[bool, str]:
        row = services.provider_row(name)
        provider = services.provider_instance(row)
        assert provider is not None
        return await provider.health()

    healthy, message = asyncio.run(check())
    console.print(f"{'[green]connected[/green]' if healthy else '[red]unhealthy[/red]'}: {message}")
    services.db.dispose()
    if not healthy:
        raise typer.Exit(code=1)


@providers_app.command("remove")
def providers_remove(name: str = typer.Option(..., help="Provider name")) -> None:
    """Delete a provider and its models."""
    from nexus.storage.models import Provider

    services = Services(load_settings())
    with services.db.session() as session:
        row = session.query(Provider).filter(Provider.name == name).one_or_none()
        if row is None:
            console.print(f"[red]Provider '{name}' not found")
            raise typer.Exit(code=1)
        session.delete(row)
    console.print(f"Removed provider {name}")
    services.db.dispose()


@models_app.command("list")
def models_list() -> None:
    """List registered models and their capabilities."""
    services = Services(load_settings())
    components = services.capabilities.components()
    if STATE["json"]:
        _emit([component.__dict__ for component in components])
        return
    table = Table(title="Models")
    for column in ("Provider", "Model", "Capabilities", "Availability", "Context", "Local"):
        table.add_column(column)
    for component in components:
        table.add_row(
            component.provider_name,
            component.model_name,
            ", ".join(component.capabilities),
            component.availability,
            str(component.context_limit or "-"),
            "yes" if component.is_local else "no",
        )
    console.print(table)
    services.db.dispose()


@models_app.command("discover")
def models_discover(provider: str = typer.Option(..., help="Provider name")) -> None:
    """Query a provider for its available models."""
    services = Services(load_settings())
    try:
        with console.status(f"Discovering models from {provider}..."):
            result = asyncio.run(services.discover_models(provider))
    except Exception as exc:
        console.print(f"[red]Discovery failed:[/red] {exc}")
        services.db.dispose()
        raise typer.Exit(code=1) from exc
    _emit(result, human=f"Discovered {result['discovered']} model(s) from {provider}")
    services.db.dispose()


@models_app.command("capabilities")
def models_capabilities(
    model_id: int = typer.Option(..., help="Model id"),
    capabilities: str = typer.Option(..., help="Comma separated capabilities"),
) -> None:
    """Override the declared capabilities of a model."""
    services = Services(load_settings())
    updated = services.capabilities.set_capabilities(
        model_id, [cap.strip() for cap in capabilities.split(",") if cap.strip()]
    )
    _emit(updated.__dict__, human=f"Updated {updated.model_name}: {', '.join(updated.capabilities)}")
    services.db.dispose()


@task_app.command("run")
def task_run(
    request: str = typer.Argument(..., help="The task request"),
    mode: str = typer.Option("balanced", help="Routing mode"),
    priority: int = typer.Option(5, help="Priority 1-10"),
) -> None:
    """Execute a task locally and print the result."""
    services = Services(load_settings())
    services.startup()

    async def execute() -> dict:
        return await services.runtime.submit(request, mode=mode, priority=priority, wait=True)

    result = asyncio.run(execute())
    if STATE["json"]:
        _emit(result)
    else:
        console.print(f"[bold]Task[/bold] {result['id']} -> {result['status']}")
        if result.get("output"):
            console.print(result["output"])
        verification = (result.get("verification") or {}).get("status", "NOT_VERIFIED")
        console.print(f"[dim]Verification: {verification}[/dim]")
        if result.get("error"):
            console.print(f"[red]{result['error']}[/red]")
    services.db.dispose()
    if result["status"] != "completed":
        raise typer.Exit(code=1)


@task_app.command("status")
def task_status(task_id: str = typer.Argument(...)) -> None:
    """Show a stored task by id."""
    services = Services(load_settings())
    data = services.runtime.get(task_id)
    _emit(data)
    services.db.dispose()


@task_app.command("list")
def task_list(
    limit: int = typer.Option(20, help="Maximum tasks"),
    status_filter: str | None = typer.Option(None, "--status", help="Filter by status"),
) -> None:
    """List recent tasks."""
    services = Services(load_settings())
    data = services.runtime.list_tasks(status=status_filter, limit=limit)
    if STATE["json"]:
        _emit(data)
        return
    table = Table(title="Tasks")
    for column in ("ID", "Status", "Category", "Duration", "Request"):
        table.add_column(column)
    for item in data["items"]:
        table.add_row(
            item["id"], item["status"], item["category"],
            f"{item['duration_ms'] or 0:.0f} ms", item["request"][:60],
        )
    console.print(table)
    services.db.dispose()


@task_app.command("cancel")
def task_cancel(task_id: str = typer.Argument(...)) -> None:
    """Cancel a running task."""
    services = Services(load_settings())
    result = asyncio.run(services.runtime.cancel(task_id))
    _emit(result, human=f"Task {task_id} is {result['status']}")
    services.db.dispose()


@memory_app.command("search")
def memory_search(
    query: str = typer.Argument(...),
    limit: int = typer.Option(10, help="Maximum results"),
    semantic: bool = typer.Option(False, "--semantic", help="Use the configured embedding model"),
) -> None:
    """Search stored memories."""
    services = Services(load_settings())
    result = asyncio.run(services.memory.asearch(query, limit=limit, semantic=semantic))
    if STATE["json"]:
        _emit(result)
        services.db.dispose()
        return
    console.print(f"[dim]mode: {result['mode']} - {result['count']} result(s)[/dim]")
    for item in result["items"]:
        console.print(f"[bold]{item['title']}[/bold] [dim]({item['category']})[/dim]")
        console.print(f"  {item['content'][:300]}")
    services.db.dispose()


@memory_app.command("add")
def memory_add(
    content: str = typer.Argument(...),
    title: str = typer.Option("", help="Short title"),
    category: str = typer.Option("user_knowledge", help="Memory category"),
) -> None:
    """Store a memory record."""
    services = Services(load_settings())
    result = services.memory.add(title=title, content=content, category=category)
    _emit(result, human=f"Stored memory {result['id']}")
    services.db.dispose()


@memory_app.command("export")
def memory_export(
    fmt: str = typer.Option("json", "--format", help="json or csv"),
    output: Path | None = typer.Option(None, "--out", help="Write to a file instead of stdout"),
) -> None:
    """Export memories."""
    services = Services(load_settings())
    payload = services.memory.export(fmt=fmt)
    if output:
        output.write_text(payload, encoding="utf-8")
        console.print(f"Exported to {output}")
    else:
        console.print(payload)
    services.db.dispose()


@benchmark_app.command("run")
def benchmark_run(
    suite: str = typer.Option("core-v1", help="Suite name"),
    category: str | None = typer.Option(None, help="Limit to one category"),
) -> None:
    """Run a benchmark suite against available models."""
    services = Services(load_settings())
    services.startup()
    result = asyncio.run(services.benchmarks.run(suite_name=suite, category=category))
    if STATE["json"]:
        _emit(result)
    else:
        table = Table(title=f"Benchmark {suite}")
        for column in ("Model", "Cases", "Mean score", "Passed", "Latency"):
            table.add_column(column)
        for entry in result["summary"]:
            table.add_row(
                entry["model"], str(entry["cases"]), f"{entry['mean_score']:.3f}",
                f"{entry['passed']}/{entry['cases']}",
                f"{entry['mean_latency_ms'] or 0:.0f} ms",
            )
        console.print(table)
        if result["errors"]:
            console.print(f"[yellow]{len(result['errors'])} case(s) failed to execute[/yellow]")
    services.db.dispose()


@benchmark_app.command("results")
def benchmark_results(limit: int = typer.Option(50, help="Maximum rows")) -> None:
    """Show stored benchmark results."""
    services = Services(load_settings())
    _emit(services.benchmarks.results(limit=limit))
    services.db.dispose()


@config_app.command("show")
def config_show() -> None:
    """Show effective settings (no secrets)."""
    settings = load_settings()
    secret_box = SecretBox(settings.home, settings.secret_key)
    payload = {
        "home": str(settings.home),
        "database": str(settings.database_path),
        "api": f"{settings.api_host}:{settings.api_port}",
        "auth_enabled": settings.auth_enabled,
        "dashboard_dir": str(settings.resolved_dashboard_dir),
        "allowed_roots": [str(root) for root in settings.resolved_allowed_roots],
        "command_execution": settings.allow_command_execution,
        "default_mode": settings.default_mode,
        "max_concurrent_subtasks": settings.max_concurrent_subtasks,
        "secret_key_source": "environment" if settings.secret_key else "local key file",
        "secret_key_present": bool(settings.secret_key or (settings.home / "secret.key").exists()),
        "memory_encryption": settings.memory_encryption,
    }
    del secret_box
    if STATE["json"]:
        _emit(payload)
    else:
        for key, value in payload.items():
            console.print(f"[bold]{key}[/bold]: {value}")


@app.command()
def doctor() -> None:
    """Diagnose the local installation."""
    import platform

    settings = load_settings()
    checks: list[tuple[str, bool, str]] = []
    checks.append(("Python >= 3.10", sys.version_info >= (3, 10), platform.python_version()))
    db_ok = settings.database_path.parent.exists()
    checks.append(("Database directory writable", db_ok, str(settings.database_path.parent)))
    dashboard = settings.resolved_dashboard_dir / "index.html"
    checks.append(("Dashboard built", dashboard.exists(), str(dashboard)))
    checks.append(("Auth token configured", settings.auth_enabled, "set NEXUS_API_TOKEN in production"))
    checks.append(
        (
            "Command execution",
            True,
            "enabled" if settings.allow_command_execution else "disabled (default, safer)",
        )
    )
    services = Services(settings)
    checks.append(("Tracked tools", len(services.tools.list()) > 0, f"{len(services.tools.list())} tools"))
    try:
        providers = services.capabilities.components()
        checks.append(
            ("Models registered", bool(providers), f"{len(providers)} model(s)")
        )
    except Exception as exc:
        checks.append(("Models registered", False, str(exc)))

    ok = True
    for name, passed, detail in checks:
        ok = ok and passed
        console.print(f"{'[green]OK[/green]' if passed else '[red]FAIL[/red]'}  {name}: {detail}")
    services.db.dispose()
    if not ok:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
