# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

- Dev: `make up` (docker-compose: FalkorDB + backend + frontend hot-reload); `make down`; `make reset-dev` (wipes FalkorDB volume + reseeds hub).
- Test: `make test` runs everything. Individually: `make test-backend`, `make test-frontend`, `make test-e2e`. Single backend test: `poetry -C backend run pytest backend/tests/unit/test_rdf_bridge.py::test_subclass_roundtrip -xvs`.
- Format / lint: `make fmt` (ruff + prettier). Type check: `make types` (mypy + tsc, regenerates `shared/ts/`).
- Seed: `make seed` (idempotent; loads gist + SKOS core + PROV-O).
- OpenAPI regen: `make openapi` (writes `shared/openapi.yaml` + `shared/ts/`).

## Architecture

Monorepo at the repo root: `backend/` (FastAPI, Poetry), `frontend/` (Next.js 15, npm with `package-lock.json`), `shared/` (OpenAPI + generated TS types + the RDF→LPG mapping spec), `ontologies/` (seed TTL files), `infra/` (docker + scripts).

**Storage is FalkorDB only, and FalkorDB is Cypher-only LPG — there is no native RDF/SPARQL.** Our translation contract lives at [`shared/RDF_LPG_MAPPING.md`](shared/RDF_LPG_MAPPING.md) and is authoritative. Every module in `backend/app/rdf_bridge/` obeys that spec. **Change the spec first, then the code.** The round-trip test suite (`backend/tests/unit/test_rdf_bridge.py`) is the gate: `rdflib.compare.isomorphic(original, export_of(import_of(g)))` must hold for every construct.

**Write-through with materialized inference.** Mutation → `rdf_bridge` → FalkorDB → post-commit hook enqueues OWL-RL reasoner + pyshacl jobs. Inferred edges carry `inferred: true, inferredBy: activityIri`. **Reads never trigger reasoning. Never reason at query time.**

**One FalkorDB graph key per ontology** (`onto:<slug>`), plus special `alignment` and `prov` graphs. Cross-ontology edges live in `alignment`. PROV-O Activity nodes live in `prov`.

**Reasoner choice**: OWL-RL (pure Python, via rdflib) is the only MVP reasoner. Do NOT add ELK/HermiT without explicit discussion — JVM dependencies are a deliberate exclusion.

**rdflib is the single source of truth** for RDF parse/serialize. owlready2 is called only by the reasoner adapter and must never parse user input directly.

**LLM layer is OpenAI-only.** Every chat and embedding call goes through `backend/app/llm/client.py`, which uses the official `openai` Python SDK. All models, endpoints, per-agent model choices live in `config.yaml`; env vars (e.g., `LLM__AGENTS__NL2CYPHER__MODEL`) override. **Never hardcode a model name or a base_url anywhere else.** Model strings use the form `<provider>/<model>`; `provider` is one of `openai | azure | openrouter | ollama`, all of which share the same OpenAI-compatible wire protocol. OpenAI's server-side prompt cache kicks in automatically for ≥1024-token prefixes; no client-side flag is required.

**Every LLM-driven feature is a LangGraph `StateGraph` under `backend/app/agents/`** — `nl2cypher`, `alignment_rerank`, `authoring_assistant`. Agents call deterministic tools for anything that must be trusted (AST check, SHACL dry-run, shortlist membership). The LLM's output is never trusted; the tools are.

**Default embedding model is `openai/text-embedding-3-large`** (3072-dim). Embeddings are stored on nodes as `embedding: [float]`, `embeddingModel`, `embeddingVersion`; recomputed only on label/definition change. FalkorDB HNSW vector index drives top-K. For offline environments, set `embeddings.model` to `ollama/nomic-embed-text` — one config change.

**Alignment suggestions** are two-stage: deterministic embedding shortlist (top-20) → LangGraph `alignment_rerank` agent produces ranked top-10 with one-line justifications. The LLM cannot introduce candidates outside the shortlist. Human accept required.

## Conventions

- FastAPI routers are thin; all logic in `services/`. Repos talk Cypher via `backend/app/falkor/client.py`.
- Every mutation emits a PROV-O `:Activity` node in the `prov` graph. No silent writes.
- Generate TS types from OpenAPI; do not hand-write API types on the frontend.
- Frontend uses TanStack Query for all API state. React Flow for graph viz (with dagre layout for trees; always filtered subgraphs, never whole ontology). react-arborist for virtualized class trees. shadcn/ui for forms.
- SHACL shapes drive individual-authoring forms automatically (`dash:PropertyShape` metadata).
- Cypher is only written via the parameterized builder in `backend/app/falkor/cypher_builder.py`; never string-concatenate user input into queries.
