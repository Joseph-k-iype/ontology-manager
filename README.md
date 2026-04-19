# Semantic Utility — Enterprise Ontology Manager

A user-friendly, AI-ready ontology manager for enterprise. Hub-and-spoke semantic layer (upper ontologies as the hub, domain ontologies as spokes), governed by RDF/OWL/SKOS, persisted in FalkorDB (Cypher LPG), orchestrated by LangGraph agents over the OpenAI API.

Built to unlock enterprise AI and digital-twin use cases by giving organizations a formal, curated semantic layer they can actually maintain.

## Quick start

```bash
cp .env.example .env              # add your OPENAI_API_KEY
make up                           # boots FalkorDB + backend + frontend
make seed                         # loads gist + SKOS core + PROV-O into FalkorDB
open http://localhost:5173
```

Default credentials (dev only): `architect@example.com` / `changeme`.

## Architecture at a glance

- **Backend** — FastAPI (Python 3.12), rdflib + owlready2 + pyshacl + OWL-RL, OpenAI SDK + LangGraph, FalkorDB async client.
- **Frontend** — Next.js 15 App Router, shadcn/ui, TanStack Query, React Flow (graph canvas), react-arborist (virtualized class tree).
- **Store** — FalkorDB (Redis-based LPG, Cypher-only). One graph key per ontology plus special `alignment` and `prov` graphs.
- **LLM** — OpenAI only (direct `openai` SDK). All models and per-agent overrides live in `config.yaml` (`LLM__AGENTS__<AGENT>__MODEL` env-var override). Azure/OpenRouter/Ollama work unchanged by pointing `base_url` at their OpenAI-compatible endpoints.

See [CLAUDE.md](CLAUDE.md) for developer conventions and [`shared/RDF_LPG_MAPPING.md`](shared/RDF_LPG_MAPPING.md) for the load-bearing RDF→LPG contract.

## User flows

1. **Architect** — import a spoke at `/ontologies/new`, then align it to the hub at `/alignments` (embedding shortlist → LangGraph rerank → accept/reject with `J`/`K` + `A`/`R`).
2. **Domain SME** — author individuals against SHACL-driven forms at `/ontologies/<slug>/individuals`.
3. **Data Steward** — edit SHACL shapes at `/ontologies/<slug>/shapes`, validate, snapshot a version at `/ontologies/<slug>/versions`, audit mutations at `/ontologies/<slug>/activities`.
4. **App Developer** — natural-language query at `/query`; edit the generated Cypher and re-run. All queries are AST-filtered read-only with LIMIT injection.
5. **Executive** — dashboard at `/` shows ontology counts, alignment status, recent activity.

## RBAC

Dev mode reads `X-Actor` and `X-Role` headers (`architect`, `sme`, `steward`, `developer`, `browser`). Swap `app.auth.rbac.current_identity` for a JWT verifier in production — the `require_role(...)` decorator stays identical.

## Commands

| Command | What it does |
|---|---|
| `make up` | Docker-compose: FalkorDB + backend + frontend with hot-reload |
| `make down` | Stops all services |
| `make reset-dev` | Wipes FalkorDB volume + reseeds hub |
| `make seed` | Loads gist + SKOS core + PROV-O (idempotent) |
| `make test` | All test suites (backend unit + integration, frontend, e2e) |
| `make test-backend` | Pytest only |
| `make test-frontend` | Vitest only |
| `make test-e2e` | Playwright only |
| `make fmt` | ruff + prettier |
| `make types` | mypy + tsc; regenerates `shared/ts/` from OpenAPI |
| `make openapi` | Regenerates `shared/openapi.yaml` and TS types |

## Running without Make or Docker

If you prefer to run the services directly (no `make`, no `docker-compose`), you need three things up: FalkorDB, the backend, and the frontend.

### 1. FalkorDB

Either run it with a single docker command, or point the backend at an existing instance. The one-liner:

```bash
docker run -d --name falkordb -p 127.0.0.1:6379:6379 falkordb/falkordb:latest
```

### 2. Backend (Python 3.12 directly)

> **Python version:** the backend targets **Python 3.12**. LangChain's internal `pydantic.v1` shim is not compatible with 3.14, and LangGraph 0.2.x has not been validated there. Use `python3.12` (or `pyenv install 3.12.x`) rather than the system default on newer macOS.

The backend uses Poetry (`backend/pyproject.toml`, `package-mode = false`). Install Poetry once (`pipx install poetry` or `curl -sSL https://install.python-poetry.org | python3 -`), then:

```bash
cd backend
poetry env use python3.12               # pin the interpreter
poetry install                          # creates a virtualenv and installs all deps
export OPENAI_API_KEY=sk-...             # required for LLM agents + embeddings
export FALKOR_HOST=127.0.0.1             # defaults to 127.0.0.1
export FALKOR_PORT=6379                  # defaults to 6379
poetry run python -m app.main           # starts uvicorn on 0.0.0.0:8000 — sqlite lands at backend/data/semantic.db
```

`config.yaml` is auto-discovered from the repo root — no env var needed when running from `backend/`.

`app/main.py` has a direct-run entrypoint that boots uvicorn. Environment overrides: `HOST`, `PORT`, `RELOAD` (`1`/`true`/`yes`/`on` to enable hot-reload), `LOG_LEVEL` (`debug`/`info`/`warning`/`error`). Hot-reload example:

```bash
RELOAD=1 LOG_LEVEL=debug poetry run python -m app.main
```

If you would rather skip Poetry entirely, activate any Python 3.12 venv and install the runtime deps by hand (the list lives under `[tool.poetry.dependencies]` in `backend/pyproject.toml`):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install "fastapi>=0.115" "uvicorn[standard]>=0.32" "pydantic>=2.9" \
    "pydantic-settings>=2.5" pyyaml structlog "rdflib>=7.1" "owlrl>=7.1" \
    "owlready2>=0.47" "pyshacl>=0.29" "falkordb>=1.0" "redis>=5.2" \
    "aiosqlite>=0.20" "openai>=1.54" "langgraph>=0.2" "langchain-core>=0.3" \
    "apscheduler>=3.10" "python-multipart>=0.0.12"
python -m app.main
```

Seed the hub once FalkorDB is up (from `backend/` with the env active so `app/` is importable):

```bash
poetry run python ../infra/scripts/seed_hub.py   # or: python ../infra/scripts/seed_hub.py
```

### 3. Frontend (Node.js directly)

```bash
cd frontend
npm install                            # uses the checked-in package-lock.json
export NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev                            # Next.js on http://localhost:5173
```

For a production build:

```bash
npm run build
npm start
```

### Minimum env vars summary

| Variable | Where | Default | Required? |
|---|---|---|---|
| `OPENAI_API_KEY` | backend | — | yes, unless every agent is switched to a local provider in `config.yaml` |
| `FALKOR_HOST` | backend | `127.0.0.1` | only if FalkorDB isn't on localhost |
| `FALKOR_PORT` | backend | `6379` | only if custom port |
| `FALKOR_PASSWORD` | backend | empty | only if FalkorDB is password-protected |
| `CONFIG_PATH` | backend | auto-discovered from repo root | only if you moved `config.yaml` elsewhere |
| `SQLITE_PATH` | backend | `data/semantic.db` (relative — `/app/data/...` in Docker, `backend/data/...` on host) | override to store elsewhere |
| `JWT_SECRET` | backend | `dev-only-change-me` | yes in `env=production` — the app refuses to boot with the dev default |
| `NEXT_PUBLIC_API_URL` | frontend | `http://localhost:8000` | if backend isn't on localhost:8000 |

## License

TBD.
