# NEXUS AI

**NEXUS AI** is an offline-first intelligence orchestration layer: one server
that discovers the AI models you already have, routes each task to the best one,
records every decision, and gives you a REST API and a dashboard to watch it
happen. It works with local models through Ollama and with any OpenAI-compatible
endpoint, plus a built-in `mock` provider for offline demos and tests.

It is **not** a chatbot and it does not train or host models. It orchestrates
them.

**Status:** early development (0.1.0). The server runs and serves its API; there
are **no automated tests** in this repository yet, so treat behaviour as
unverified until you try it.

## What it does

- **Model discovery** — lists the models each provider actually has, without
  guessing names (`POST /models/discover`).
- **Routing** — 6 explicit modes (`balanced`, `fast`, `quality`,
  `low_resource`, `cost_efficient`, `capability`), weighted over quality,
  reliability, benchmark score, availability, latency, cost and resource use,
  with every decision recorded and a feedback endpoint to learn from.
- **Run tracking** — every run gets an ID; you can read its results, logs,
  capabilities and SSE event stream (`GET /tasks/{task_id}/events/stream`).
- **Memory** — namespaced key/value memory: add, search by category, delete a
  record, import/export and clean up.
- **Tool calling** — registered tools can be listed and run through the API
  (`GET /system/tools`, `POST /system/tools/{tool_id}/run`).
- **Policy & audit** — settings, an audit log and plugin listing under
  `/system`.
- **Observability** — health, system info, metrics and an export endpoint.

## Requirements

- Python 3.10+ (developed on 3.12)
- [Ollama](https://ollama.com) only if you want local models
- No database server: state is SQLite, created automatically
- Node 20+ only if you want to build the dashboard from source

## Install

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate    # macOS/Linux

pip install -e ".[dev]"
```

The runtime dependencies are FastAPI, uvicorn, SQLAlchemy, pydantic, httpx,
psutil, typer, rich and cryptography.

## Quick start

```bash
# 1. Start the server (127.0.0.1:8788 by default, dashboard and API together)
nexus serve

# 2. See what you have and what the service reports
nexus status

# 3. Add a provider (Ollama is the local preset)
nexus providers add --name local --kind ollama --base-url http://localhost:11434
nexus providers test local
nexus models discover

# 4. Run a task
nexus task run "Summarise this repository"
```

Provider keys come from the environment or the CLI; nothing is written to
source files.

## CLI commands

```bash
nexus init                    # first run: create config/state
nexus serve                   # API on 127.0.0.1:8788 + dashboard at /
nexus status

# Providers
nexus providers list
nexus providers add --name <name> --kind ollama --base-url http://localhost:11434
                   # --kind: ollama | openai_compatible | openai | mock
nexus providers test <name>
nexus providers remove <name>

# Models
nexus models list
nexus models discover
nexus models capabilities

# Tasks
nexus task run "<prompt>" [--mode balanced|fast|quality|low_resource|cost_efficient|capability]
nexus task status <id>
nexus task list
nexus task cancel <id>

# Memory
nexus memory search <text>
nexus memory add <key> <value>
nexus memory export

# Benchmarks and configuration
nexus benchmarks run
nexus benchmarks results
nexus config show
```

Grouped under `providers`, `models`, `task`, `memory`, `config` and
`benchmarks`; run `nexus <group> --help` for the flags.

## API

49 endpoints across 8 routers, all under `/api/v1`:

- `health`, `system` — liveness, version, overview
- `models` — discovery, list, patch
- `providers` — add/remove/test a provider, list capabilities
- `routing` — modes, categories, decisions, feedback
- `tasks` — create a task, read results/events/verifications, cancel
- `memory` — namespaced key/value memory (add, search, delete, import/export)
- `benchmarks` — benchmark suites and history

OpenAPI: `http://127.0.0.1:8788/api/v1/openapi.json`. The route table above is
authoritative for this version.

## Dashboard

`dashboard/` is a Vite + React single-page app (Overview, Models, Providers,
Memory, Tasks, Settings). Build with `npm --prefix dashboard install &&
npm --prefix dashboard run build`; the server serves it at `/` when the build
output is present (the status page tells you if it is not).

## Configuration

Everything is driven by the `NEXUS_` environment prefix, for example:

| Variable | Meaning |
| --- | --- |
| `NEXUS_HOME` | State directory (default `~/.nexus`) |
| `NEXUS_DB_PATH` | SQLite path (default `$NEXUS_HOME/nexus.db`) |
| `NEXUS_API_TOKEN` | Bearer token the API requires (empty = none) |
| `NEXUS_API_PORT` / `NEXUS_API_HOST` | HTTP bind address (default `127.0.0.1:8788`) |
| `NEXUS_DEFAULT_MODE` | Default routing mode (`balanced`) |
| `NEXUS_ALLOW_COMMAND_EXECUTION` | Must be `true` before any tool can run a command |

These are pydantic settings read from the environment and an optional `.env`;
the authoritative list is in [`nexus/config.py`](nexus/config.py). Note that the
API token is empty by default, so the server trusts its loopback interface
only — set `NEXUS_API_TOKEN` before exposing it beyond localhost.

## Testing

**There are no test files in this repository.** `pyproject.toml` configures
pytest, so `pip install -e ".[dev]" && pytest` will currently find nothing.
Test coverage is the next thing to add; the `mock` provider exists so a suite
can be written without any network or local model.

## License

MIT — see [LICENSE](LICENSE).

المبرمج: **محمد حسام العزام (Muhammad Husam Al-Azzam)** — PSHE Studio.
