# Security

This document is the security baseline for Semantic Utility. It lists
threats we considered, what we have fixed, and what must be done before a
production deployment.

## Reporting

If you believe you've found a vulnerability, please email
`security@semanticutility.example` with the details. Do not open a public
issue. We aim to acknowledge within two business days.

## Threat model

| Asset | Primary threats |
|---|---|
| FalkorDB graph (ontologies, individuals, alignments) | Cypher injection; unauthenticated writes; DoS via enormous imports or reasoner loops |
| SHACL shapes / version snapshots (SQLite) | Tampering with validation rules; deletion of audit trail |
| LLM integration | Prompt injection that turns into a write (bypassing read-only guard); leaking schema/PII to a third-party provider |
| Audit log (`prov` graph) | Tampering or silent drop of mutation records |
| Secrets (OpenAI key, JWT secret, FalkorDB password) | Accidental commit; exposure via logs; exposure through the browser bundle |

## Controls in place

### Authentication & authorisation

- All mutating endpoints (`POST`/`PUT`/`PATCH`/`DELETE`) are gated by
  `require_role(...)` — see `backend/app/auth/rbac.py`.
- Five roles (`architect`, `sme`, `steward`, `developer`, `browser`) with
  least-privilege scoping per resource.
- Default identity falls back to `architect` only in `env=dev`. In
  staging/production an unset identity is rejected by the upstream auth
  layer (JWT middleware — see `ENTERPRISE.md`).

### Input handling

- **File uploads** (`/ontologies/import`) capped at **50 MiB** and a strict
  format whitelist (`turtle`, `ttl`, `xml`, `rdf/xml`, `json-ld`, `jsonld`,
  `nt`, `n3`). Over-size uploads return HTTP 413.
- **Pydantic models** enforce shape + type on every POST/PUT body.
- **IRIs and slugs** pass through `sanitize_label` before being used as
  Cypher labels — see §"Cypher" below.

### Cypher safety

- All Cypher is emitted from `backend/app/falkor/cypher_builder.py` with
  `$param` placeholders. User input is **never** concatenated into query
  text. The single exception is `ensure_indexes`, which runs through
  `sanitize_label` first.
- The read-only workbench and the `nl2cypher` LLM output both run through
  `backend/app/query/cypher.py::validate_cypher`, which:
  - strips block comments (`/* … */`) and line comments (`//`, `#`)
    before pattern-matching, blocking comment-hiding bypasses;
  - rejects any multi-statement query (`MATCH … ; CREATE …`);
  - hard-denies `CALL`, `LOAD CSV`, `USING PERIODIC COMMIT`, and
    `FOREACH`;
  - masks string-literal contents before running the configurable
    deny-list regex, so legitimate data containing keywords (e.g. a
    label `"DELETE"`) isn't rejected but the keyword can't be used as
    code;
  - injects `LIMIT <default>` when absent and enforces a per-query
    timeout from `config.yaml`.
- Regression tests cover every bypass class above
  (`backend/tests/unit/test_cypher_guardrail.py`).

### Transport & middleware

- **Security headers** on every response via `SecurityHeadersMiddleware`:
  `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`,
  `Cross-Origin-Opener-Policy`, `Permissions-Policy`, a locked-down
  `Content-Security-Policy`, and HSTS when the request is over TLS.
- **CORS** allow-list driven by `BACKEND_CORS_ORIGINS`. Methods are
  restricted to the set the app actually needs; headers are an explicit
  allow-list (no `*`). `allow_credentials=True` is only safe because the
  origin list is explicit.
- **Rate limiting** on the expensive / externally-billable endpoints:
  `/query/*` (30/min), `/alignments/suggestions` (20/min),
  `/alignments/embed` (5/min), `/ontologies/import` (10/min). Exceeded
  limits return HTTP 429 with a `Retry-After` header. Set
  `TRUST_FORWARDED_FOR=true` only when the service sits behind a trusted
  reverse proxy.

### Secrets

- **No secrets in the repository.** `.env` is gitignored; `.env.example`
  contains placeholders only.
- `JWT_SECRET` must be overridden before `env=production`; `create_app`
  refuses to boot with the dev default outside `env=dev`/`staging`.
- FalkorDB password is optional but strongly recommended once exposed
  beyond the compose network.
- Docker-compose binds FalkorDB's port to `127.0.0.1` only. It's
  reachable from the `backend` service via the compose network; external
  access requires an explicit port publish.

### LLM integration

- Only **OpenAI** is called (via the official `openai` Python SDK).
  Nothing is proxied through a third-party LLM aggregator by default.
- The `alignment_rerank` agent is hard-constrained to the embedding
  shortlist: its output IRIs are filtered against the shortlist map, so
  hallucinated IRIs are dropped deterministically
  (`backend/app/agents/alignment_rerank.py::_parse_and_filter`).
- The `nl2cypher` agent's Cypher output flows through `validate_cypher`
  before execution — the LLM cannot issue writes even under prompt
  injection.

### Audit trail

- Every mutation records a PROV-O `:Activity` node in the dedicated
  `prov` FalkorDB graph (`backend/app/governance/prov.py`). `actor`,
  `role`, timestamps, and a payload hash are included.
- The audit graph is not exposed for writes — `list_for_slug` and
  `list_recent` are read-only endpoints gated by auth.

## Known gaps (must address before production)

- **JWT authentication is not yet enabled in the default FastAPI app.**
  Today the RBAC layer trusts `X-Actor`/`X-Role` headers, which is
  appropriate only for dev. `ENTERPRISE.md` tracks the JWT rollout work.
- **TLS termination** is the deployer's responsibility. Run the backend
  behind a TLS-terminating proxy (nginx, Caddy, ALB) and set
  `TRUST_FORWARDED_FOR=true` so rate limiting keys off the real client
  IP.
- **Secrets rotation** (OpenAI, JWT) is manual. Wire to a secret manager
  (AWS Secrets Manager, Vault) in production.
- **Dependency CVE sweep** runs via `poetry check` and `npm audit`; see
  `ENTERPRISE.md` for the scheduled job.
- **Distributed rate limiting** — the current middleware is in-process.
  For HA deployments swap it for a Redis-backed limiter (the interface
  in `app.core.security.RateLimitMiddleware` is a drop-in).

## Past findings (changelog)

| Severity | Finding | Fix |
|---|---|---|
| Critical | Cypher label interpolation in `ensure_indexes` (`falkor/client.py`) | Sanitize via `sanitize_label` before interpolation. |
| Critical | Import endpoint accepted arbitrary file size and format | 50 MiB cap, strict format whitelist, HTTP 413 on oversize. |
| Critical | Default JWT secret could boot in production | Fail-fast in `create_app` when `env=production` and secret is unset. |
| High | Nine mutating endpoints had no auth guard | `require_role(...)` added to ontology CRUD, alignment CRUD, reasoner, shapes, versions, embed, query. |
| High | CORS allowed `*` methods + headers with credentials | Explicit method and header allow-lists. |
| High | Cypher guardrail bypassable via comments, multi-statement, and `CALL` | Comment-stripping, statement-splitting, `CALL`/`LOAD CSV`/`FOREACH` hard-deny, string-literal masking. |
| Medium | FalkorDB exposed on `0.0.0.0:6379` | Bound to `127.0.0.1` in `docker-compose.yml`. |
| Medium | No rate limiting on LLM-touching endpoints | `RateLimitMiddleware` with per-prefix budgets. |
| Low | No baseline security headers | `SecurityHeadersMiddleware` applied globally. |
