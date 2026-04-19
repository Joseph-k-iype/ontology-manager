# Technical architecture

This document is the canonical technical reference for Semantic Utility.
It explains how the pieces fit together, where the invariants live, and
where to look when something breaks.

Companion docs:
- [`USER_JOURNEYS.md`](USER_JOURNEYS.md) — how end-users use the product
- [`../SECURITY.md`](../SECURITY.md) — threat model and controls
- [`../shared/RDF_LPG_MAPPING.md`](../shared/RDF_LPG_MAPPING.md) — the load-bearing translation contract
- [`../CLAUDE.md`](../CLAUDE.md) — repo conventions for contributors and AI agents

## System overview

```mermaid
flowchart TB
    subgraph Client
      UI["Next.js 15<br/>App Router<br/>shadcn/ui<br/>TanStack Query<br/>React Flow · react-arborist"]
    end
    subgraph Server
      API["FastAPI 0.115<br/>Python 3.12"]
      RB["rdf_bridge<br/>rdflib"]
      SHACL["pyshacl"]
      REAS["OWL-RL"]
      AG["LangGraph agents<br/>nl2cypher · alignment_rerank · authoring"]
      LLM["llm.client<br/>openai AsyncOpenAI · AsyncAzureOpenAI"]
      GOV["governance<br/>versions · diff · PROV-O · audit"]
      JOBS["APScheduler<br/>reasoner · embedding refresh · validation"]
      FC["falkor.client<br/>async falkordb-py"]
    end
    subgraph Store
      F[("FalkorDB<br/>Cypher LPG<br/>graphs — onto, alignment, prov")]
      SQ[("SQLite<br/>users · sessions<br/>shape registry<br/>version metadata")]
    end
    subgraph External
      O["OpenAI — or Azure · OpenRouter · Ollama<br/>via OpenAI-compatible base_url"]
    end

    UI -->|HTTPS JSON| API
    API --> RB
    API --> SHACL
    API --> AG
    API --> GOV
    API --> FC
    AG --> LLM
    LLM --> O
    RB --> FC
    GOV --> FC
    JOBS --> REAS
    REAS --> FC
    FC --> F
    GOV --> SQ
    API --> SQ
```

### Why these choices (condensed)

| Decision | Rationale | Pin |
|---|---|---|
| FalkorDB, not RDF store | Cypher is the only query dialect we need; LPG + modules like vector index are operationally cheap. We own RDF↔LPG translation. | `shared/RDF_LPG_MAPPING.md` |
| rdflib for parse/serialize | Single source of truth. owlready2 only touches the reasoner adapter. | `backend/app/rdf_bridge/` |
| OWL-RL for reasoning | Pure Python, no JVM, sufficient for hub/spoke inference. | `backend/app/reasoner/` |
| OpenAI SDK direct, not LiteLLM | Lower surface area, direct telemetry, Azure/OpenRouter/Ollama still work by pointing `base_url` at their OpenAI-compatible endpoints. | `backend/app/llm/client.py` |
| LangGraph agents | Deterministic tool calls around untrusted LLM output. Every LLM result is validated by a tool. | `backend/app/agents/` |
| SHACL shapes drive UI forms | One source of truth for constraints; `dash:PropertyShape` metadata becomes the form schema. | `backend/app/shacl/` |
| SQLite alongside FalkorDB | Relational metadata (users, sessions, shape registry) lives where it belongs; ontology content stays in the graph. | `backend/data/semantic.sqlite` |

## Backend module map

| Module | Purpose | Key files |
|---|---|---|
| `api/` | Thin routers, Pydantic schemas, RBAC decorators | `ontologies.py`, `alignments.py`, `query.py`, `shapes.py`, `versions.py`, `reasoner.py`, `activities.py`, `health.py` |
| `auth/` | Identity + role enforcement | `rbac.py` (`Role`, `Identity`, `current_identity`, `require_role`) |
| `core/` | Middleware, logging, shared exceptions, pagination | `security.py` (headers + rate limit), `exceptions.py`, `logging.py` |
| `config.py` | Typed settings + YAML loader with env overrides | — |
| `falkor/` | Async FalkorDB client + parameterized query builder | `client.py`, `cypher_builder.py` |
| `rdf_bridge/` | RDF ↔ LPG translation (the contract) | `parser.py`, `mapper.py`, `serializer.py`, `blank_nodes.py`, `iri.py` |
| `ontology/` | CRUD for Ontology/Class/Property/Individual | `service.py`, `repo.py` |
| `shacl/` | pyshacl wrapper, shape store, form-schema generator | — |
| `reasoner/` | OWL-RL adapter + materializer | `owl_rl_adapter.py`, `materializer.py` |
| `alignment/` | Cross-ontology mappings + embedding+agent suggester | `suggester.py` |
| `embedding/` | OpenAI-embedding wrapper + HNSW index ops | — |
| `llm/` | OpenAI SDK wrapper; schema-summary cache key | `client.py`, `schema_context.py` |
| `agents/` | LangGraph StateGraphs | `nl2cypher.py`, `alignment_rerank.py` |
| `query/` | Read-only Cypher guardrail + executor | `cypher.py`, `executor.py` |
| `governance/` | Version snapshots, diff, PROV-O emission, audit | `versions.py`, `diff.py`, `prov.py`, `audit.py` |
| `jobs/` | APScheduler tasks | reasoner debounce, nightly re-materialize, embedding refresh |

## Graph topology inside FalkorDB

```mermaid
flowchart LR
    subgraph FalkorDB
      G1[("onto:gist")]
      G2[("onto:skos-core")]
      G3[("onto:acme-sales")]
      A[("alignment")]
      P[("prov")]
    end
    G3 -. EQUIVALENT_CLASS .-> A
    A -. EXACT_MATCH .-> G1
    G3 -. mutation .-> P
    G1 -. import .-> P
```

- **`onto:<slug>`** — one graph key per ontology. Classes, properties,
  individuals, and their intra-ontology relations live here. The
  reasoner materializes entailments in-place, tagged `inferred: true`.
- **`alignment`** — cross-ontology edges only (`EQUIVALENT_CLASS`,
  `EXACT_MATCH`, `CLOSE_MATCH`, `SUBCLASS_OF` links across graphs).
  Carrying these in a dedicated graph makes hub/spoke queries cheap and
  lets the reasoner scope its run cleanly.
- **`prov`** — PROV-O `:Activity` nodes for every mutation. Entities
  carry `-[:WAS_GENERATED_BY]->(:Activity)` and
  `-[:WAS_DERIVED_FROM]->(:Entity)`. Inferred edges additionally carry
  `inferredBy: activityIri` inline for fast path.

## Request lifecycle: a write

```mermaid
sequenceDiagram
    autonumber
    participant UI
    participant MW as SecurityHeaders_RateLimit
    participant API as FastAPI_router
    participant RBAC as require_role
    participant SVC as service_layer
    participant RB as rdf_bridge
    participant FC as falkor_client
    participant F as FalkorDB
    participant PROV as governance_prov
    participant JQ as APScheduler
    participant REAS as OWL_RL_adapter
    participant SHACL as pyshacl

    UI->>MW: POST /api/v1/ontologies/acme-sales/classes
    MW->>MW: attach security headers
    MW->>MW: rate-limit bucket check
    MW->>API: route
    API->>RBAC: Depends require_role architect
    RBAC-->>API: Identity actor, role
    API->>SVC: create_class payload, identity
    SVC->>RB: triples for new class
    RB->>FC: parameterized MERGE Cypher
    FC->>F: execute on onto:acme-sales
    SVC->>PROV: Activity actor, role, hash, ts
    PROV->>FC: write to prov graph
    SVC-->>API: ClassDTO
    API-->>UI: 201 Created

    Note right of JQ: debounced 500ms per slug
    JQ->>REAS: run_for slug
    REAS->>FC: load subgraph onto:acme-sales
    REAS->>REAS: owlrl DeductiveClosure expand
    REAS->>FC: write entailed edges, inferred=true
    REAS->>PROV: Activity reason

    Note right of JQ: SHACL on-write for individuals
    JQ->>SHACL: validate_subgraph individual_iri
    SHACL-->>JQ: conforms or violations
    JQ->>FC: ValidationReport
```

Key invariants:
- Every write path hits `require_role(...)` and emits a PROV `:Activity`.
- No user-supplied string is ever concatenated into Cypher — all input
  is bound via `$param`. The one place interpolation happens
  (`ensure_indexes`) runs through `sanitize_label` first.
- Reasoning is always async and always in-process. Reads never block on
  it. Debounce is 500ms per ontology; nightly re-materialize at 02:00
  resets drift.

## Request lifecycle: a natural-language query

```mermaid
sequenceDiagram
    autonumber
    participant UI as query_page
    participant API as POST_query_nl
    participant RL as RateLimit_30_per_min
    participant G as nl2cypher_graph
    participant SC as schema_context
    participant LLM as openai_AsyncOpenAI
    participant GUARD as validate_cypher
    participant EX as query_executor
    participant F as FalkorDB

    UI->>RL: POST prompt, slug
    RL->>API: pass within budget
    API->>G: run_graph prompt, slug
    G->>SC: build slug mode=summary
    SC-->>G: ~4k token summary, cacheable, SHA256 key
    G->>LLM: chat.completions gpt-5 temp 0.1
    LLM-->>G: cypher candidate
    G->>GUARD: strip comments, split, mask literals, deny-regex
    alt valid
      GUARD-->>G: ValidatedQuery with LIMIT
      G->>EX: execute cypher, timeout=5s
      EX->>F: run on onto slug
      F-->>EX: rows
      EX-->>G: rows + explain
      G-->>API: cypher, rows, explanation
    else invalid
      GUARD-->>G: CypherGuardError
      G->>LLM: fix prompt, error fed back
      LLM-->>G: retry cypher
      G->>GUARD: re-validate
    end
    API-->>UI: 200 with cypher, rows, explanation
```

The guardrail rejects every bypass class in
`backend/tests/unit/test_cypher_guardrail.py`: comment hiding,
multi-statement, `CALL`, `LOAD CSV`, `FOREACH`, `USING PERIODIC
COMMIT`, backtick-escaped keywords. String literals are masked so
legitimate data containing the word `DELETE` does not false-positive.

## Alignment suggester: embedding shortlist + LangGraph rerank

```mermaid
flowchart LR
    A["Spoke class<br/>label + definition"] --> B["llm.embed<br/>text-embedding-3-large"]
    B --> C["FalkorDB HNSW<br/>db.idx.vector.queryNodes<br/>top-20"]
    C --> D["shortlist candidates — top 20"]
    D --> E["alignment_rerank agent"]
    E --> F["openai chat.completions<br/>gpt-5 · temp 0.0"]
    F --> G["ranked top-10 with justifications"]
    G --> H["_parse_and_filter<br/>strips any IRI not in shortlist"]
    H --> I["HTTP response"]
```

The invariant is that **the LLM can only reorder and justify — it
cannot introduce new IRIs.** Any IRI that doesn't appear in the
shortlist map is dropped by `_parse_and_filter`. Embeddings are
recomputed only on label/definition change and stored on the node as
`embedding: [float]`, `embeddingModel`, `embeddingVersion`.

## Reasoner pipeline

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Debounce: mutation event
    Debounce --> Load: 500ms elapsed
    Load: load onto graph, overlay hub if any
    Load --> Expand
    Expand: owlrl DeductiveClosure expand
    Expand --> Diff
    Diff: compare against pre-snapshot
    Diff --> Write
    Write: write new edges inferred true, delete stale
    Write --> Prov
    Prov: emit Activity
    Prov --> Idle
    Idle --> Load: nightly 02 00
    Idle --> Load: manual POST reason
```

- **Scope**: never crosses graph boundaries except via explicit
  `owl:imports` on the hub.
- **Cross-ontology inference**: opt-in per alignment edge with
  `allowCrossOntologyInference: true`.
- **Idempotence**: running twice with no writes in between produces a
  no-op diff — enforced by a unit test.

## LLM layer

```mermaid
flowchart LR
    subgraph Config
      Y["config.yaml<br/>llm.agents.*<br/>llm.providers.*"]
      E["env overrides<br/>LLM__AGENTS__NL2CYPHER__MODEL=..."]
    end
    Y --> C[AppConfig]
    E --> C
    C --> L["llm.client.LLMClient"]
    L -->|provider = openai| OAC[AsyncOpenAI]
    L -->|provider = azure| AZ[AsyncAzureOpenAI]
    L -->|provider = openrouter| OAC
    L -->|provider = ollama| OAC
    OAC -->|base_url| HTTPS["OpenAI-compatible endpoint"]
    AZ -->|azure_endpoint and api_version| AZURE["Azure OpenAI"]
```

- Model spec is `"<provider>/<model>"`, e.g. `"openai/gpt-5"`.
  `_split_model` extracts the two.
- Clients are cached per `(api_key, base_url)` — no per-request
  re-auth.
- Azure gets its own client (`AsyncAzureOpenAI`) because it takes
  `azure_endpoint` + `api_version` rather than `base_url`.
- Ollama's `base_url` auto-appends `/v1` if missing; its API key is
  a throwaway string per its docs.
- Prompt caching: OpenAI caches automatically for prompts ≥1024 tokens;
  nothing to configure. The schema summary is ~4k tokens so the
  `/query` hot path benefits.

### Configuration precedence

```mermaid
flowchart LR
    A["config.yaml defaults"] --> C["merge"]
    B["env vars<br/>LLM__AGENTS__X__Y"] --> C
    D["dotenv secrets<br/>OPENAI_API_KEY etc"] --> S["Settings"]
    C --> AC["AppConfig"]
    S --> AC
    AC --> APP["FastAPI app"]
```

Secrets never live in `config.yaml`; only env-var references
(`api_key_env: OPENAI_API_KEY`) do. `get_settings()` + `get_config()`
are `lru_cache`'d so the YAML is parsed once at boot.

## Security surface (summary)

See [`../SECURITY.md`](../SECURITY.md) for the full threat model. Key
defense lines visible from the architecture:

1. **Identity** — `auth/rbac.py::current_identity` → `Identity(actor, role)`.
   Today reads `X-Actor`/`X-Role` headers; production swaps in a JWT
   verifier without changing `require_role(...)` call sites.
2. **Authorization** — `Depends(require_role(Role.X, ...))` on every
   mutating route. Missing decorator is a PR-blocking lint.
3. **Cypher safety** — `query/cypher.py::validate_cypher` is the single
   gate for any query that didn't originate from `cypher_builder.py`.
4. **File intake** — 50 MiB cap + format whitelist on
   `/ontologies/import` with streaming-read cutoff.
5. **Transport** — `SecurityHeadersMiddleware` (CSP locked down,
   frame-ancestors none, HSTS on TLS) + `RateLimitMiddleware` per
   prefix budget.
6. **Secrets** — `.env` gitignored; `create_app` fails fast if
   `env=production` and `JWT_SECRET` is still the dev default.
7. **Audit** — every mutation lands a PROV `:Activity`. The `prov`
   graph has no write endpoint.

## Deployment topology

### Local dev (docker-compose)

```mermaid
flowchart LR
    DEV["Developer"] -->|"localhost 5173"| FE["frontend<br/>Next.js hot-reload"]
    DEV -->|"localhost 8000"| BE["backend<br/>uvicorn reload"]
    FE --> BE
    BE -->|"falkordb 6379<br/>compose network"| F[("falkordb<br/>bound to loopback")]
    BE -->|"file volume"| CFG["/app/config.yaml ro"]
    BE -->|"file volume"| ONTS["/app/ontologies ro"]
    BE -->|"sqlite volume"| SQ[("backend_sqlite")]
    BE -->|"HTTPS"| OAI["OpenAI"]
```

FalkorDB binds to `127.0.0.1:6379` only; the browser and any debugging
tools go through a published host port behind loopback, never 0.0.0.0.

### Production target

```mermaid
flowchart LR
    U["Users"] -->|"HTTPS"| LB["TLS-terminating proxy<br/>nginx or ALB or Caddy"]
    LB --> API1["backend pod N"]
    LB --> API2["backend pod M"]
    API1 --> REDIS[("Redis<br/>rate-limit token bucket")]
    API2 --> REDIS
    API1 --> FC[("FalkorDB cluster")]
    API2 --> FC
    API1 --> SEC["Secrets manager<br/>AWS SM or Vault"]
    API1 -->|"HTTPS"| O["OpenAI or Azure OpenAI"]
    FE["Next.js static and edge"] -->|"HTTPS"| LB
    LB --> AUTH["OIDC or SSO"]
    AUTH --> API1
```

Key deltas from dev:
- **TLS terminated upstream** (Caddy/ALB/nginx) and
  `TRUST_FORWARDED_FOR=true` so rate limiting keys off the real
  client IP.
- **Distributed rate limiter** backed by Redis (swap the in-process
  middleware; the interface is a drop-in).
- **JWT/OIDC** at the edge instead of `X-Actor`/`X-Role` headers.
- **Secrets** rotated via AWS Secrets Manager or Vault; never static
  env files on disk.
- **FalkorDB** in HA mode with AOF+RDB both on, nightly snapshot to
  object storage.

## Data contracts

### API

Generated from FastAPI into `shared/openapi.yaml`; TS types built by
`make openapi` and written to `shared/ts/`. **Frontend never hand-writes
API types.**

### RDF→LPG

Frozen in [`shared/RDF_LPG_MAPPING.md`](../shared/RDF_LPG_MAPPING.md).
Changing it means changing the round-trip test suite
(`backend/tests/unit/test_rdf_bridge.py`) in the same PR. The gate is
`rdflib.compare.isomorphic(original, export_of(import_of(g))) == True`
for every construct.

### Agent state

Each LangGraph agent has a `TypedDict` state at the top of its module.
State transitions are explicit in the `StateGraph` edges. Nothing is
implicit — this is intentional so tests can assert per-node behavior
with frozen LLM responses.

## Observability

- **Logs** — structured JSON via `app/core/logging.py`. Each request
  carries `actor`, `role`, `route`, `status`, `duration_ms`.
- **PROV graph** — the tamper-evident audit trail of who did what and
  when. Read via `/api/v1/activities`.
- **LLM telemetry** — `ChatResult.{prompt_tokens, completion_tokens,
  cached_tokens}` is logged per call. Cached token ratio on `/query/nl`
  is the hit-rate metric to watch.
- **Rate-limit counters** — emitted as log events when a bucket
  exceeds. Wire to Prometheus for production.

## Testing pyramid

| Layer | Tool | Scope |
|---|---|---|
| Unit | pytest | rdf_bridge constructs (one test per mapping row), cypher guardrail (every bypass class), agent node isolation with frozen LLM responses, config parsing |
| Integration | pytest + testcontainers FalkorDB | import → align → reason → validate end-to-end |
| Contract | generated OpenAPI | TS types always match server shape |
| E2E | Playwright | five persona flows from `USER_JOURNEYS.md` |
| Perf smoke | pytest-benchmark | 10k-class import <60s; materialize <30s; class tree <500ms |

The critical gate is the RDF bridge round-trip. Everything else is
structural; that one is load-bearing.

## Performance targets (MVP)

| Operation | Target |
|---|---|
| `/ontologies/import` (10k classes) | <60s |
| Reasoner materialize after import | <30s |
| `/classes?tree=true` (full hub) | <500ms |
| `/alignments/suggestions` (top-10) | <2s (embedding cached) |
| `/query/nl` cold | <4s |
| `/query/nl` warm (schema summary cached) | <2s |

Benchmarks live in `backend/tests/perf/` and run on CI for the gist
fixture; a full 10k-class bench runs in the `make bench` job.

## Where to start reading code

1. [`shared/RDF_LPG_MAPPING.md`](../shared/RDF_LPG_MAPPING.md) — the
   contract that everything depends on.
2. [`backend/app/rdf_bridge/mapper.py`](../backend/app/rdf_bridge/mapper.py)
   — the translation itself.
3. [`backend/app/query/cypher.py`](../backend/app/query/cypher.py) —
   the guardrail.
4. [`backend/app/agents/nl2cypher.py`](../backend/app/agents/nl2cypher.py)
   — the canonical LangGraph agent shape.
5. [`backend/app/main.py`](../backend/app/main.py) — how it all wires
   together (middleware order, CORS, router mount).
