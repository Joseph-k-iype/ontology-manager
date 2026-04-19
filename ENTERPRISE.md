# Enterprise hardening

This document is the scope of work that turns the MVP into a
production-grade enterprise deployment. It is the canonical reference
for what the MVP defers, the order in which the remaining work should
land, and the operating posture each item targets.

Companion docs:
- [`SECURITY.md`](SECURITY.md) — threat model and the controls in place today
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — system diagram, request lifecycle
- [`docs/USER_JOURNEYS.md`](docs/USER_JOURNEYS.md) — per-persona flows

## Posture delta (MVP → enterprise)

| Area | MVP posture | Enterprise posture |
|---|---|---|
| Identity | `X-Actor` / `X-Role` headers trusted | OIDC / SAML SSO at edge; JWT verified in-app |
| Authorization | `require_role(...)` on every mutating route (correct today) | unchanged; gains group-based mapping from IdP claims |
| Transport | TLS is deployer's responsibility | TLS terminated at load balancer; HSTS preload opt-in |
| Rate limiting | In-process fixed-window per prefix | Redis-backed distributed limiter; tenant-aware budgets |
| Secrets | `.env` file, static | AWS Secrets Manager / HashiCorp Vault; rotation automated |
| Audit | PROV `:Activity` per mutation, in FalkorDB | additionally streamed to SIEM (Splunk / Datadog) via OpenTelemetry logs |
| Storage HA | Single FalkorDB + RDB/AOF | FalkorDB HA pair; nightly snapshot to object storage; PITR |
| Observability | Structured JSON logs | OpenTelemetry traces + metrics + logs; Prometheus + Grafana dashboards |
| Dependency CVE | `npm audit` clean on lockfile; `poetry check` clean | Continuous scanning (Dependabot / Renovate); image scanning (Trivy) in CI |
| LLM egress | Direct OpenAI call from pod | Egress proxy with allow-list; prompt redaction for PII; per-tenant quotas |
| Frontend delivery | `next dev` in container | Build → S3 + CloudFront (or equivalent); CSP report-URI wired |
| Runtime | `docker compose up` | Kubernetes with HPA; PDBs; NetworkPolicies; non-root; read-only rootfs |
| Data retention | No retention policy | Configurable per graph (prov, alignment, onto:*) with legal-hold support |

## The seven gates

The work is sequenced as seven gates. Each gate is shippable on its own
and unblocks the next. Every gate includes the concrete artifacts
(endpoints, flags, tests) that prove it's done.

### Gate 1 — Identity: OIDC / SAML SSO + JWT

**Goal:** kill the dev-only `X-Actor` / `X-Role` header path for
`env != dev`. Every real request carries a verified JWT.

Scope:
- New middleware `app/auth/jwt.py` that verifies RS256/RS512 JWTs
  against an IdP's JWKS endpoint. Cached keys, automatic rotation.
- `current_identity` checks JWT first, falls through to headers only
  when `settings.env == "dev"`. In staging/prod, missing JWT → 401.
- IdP group → role mapping in `config.yaml`:
  ```yaml
  auth:
    jwt:
      issuer: https://login.example.com
      audience: semantic-utility
      jwks_url: https://login.example.com/.well-known/jwks.json
      leeway_seconds: 30
    group_to_role:
      "semantic-architects": architect
      "semantic-stewards":   steward
      "semantic-smes":       sme
      "semantic-developers": developer
      "semantic-viewers":    browser
  ```
- Frontend: login button → OIDC authorization-code + PKCE flow via the
  IdP's hosted UI. Token stored in httpOnly secure cookie set by the
  backend; refresh-token rotation on the `/auth/refresh` endpoint.
- `create_app` fail-fast: if `env in {"prod","production","staging"}`
  and `auth.jwt.issuer` is empty, the server refuses to boot.

Exit:
- An integration test proves that with `env=prod` and no JWT, every
  mutating endpoint returns 401.
- SAML-based SSO (for enterprises that are still on SAML) is covered
  by the same flow via the IdP's SAML→OIDC bridge. No code path
  change inside this repo.

### Gate 2 — Transport: TLS and security hardening at the edge

**Goal:** confidentiality + integrity on the wire; no plaintext except
for `/healthz` on the pod port.

Scope:
- Deploy recipe for nginx, Caddy, and AWS ALB as reference. Each
  terminates TLS 1.3 (1.2 minimum), forwards to the backend service,
  and sets `X-Forwarded-For` so rate limiting keys off the real
  client IP.
- Backend: set `TRUST_FORWARDED_FOR=true` behind trusted proxies.
- HSTS preload opt-in documented; turned on only after a clean
  `Strict-Transport-Security` rollout window.
- CSP report-URI wired to a logging endpoint so blocked resources are
  visible. Backend already locks down CSP (`default-src 'none';
  frame-ancestors 'none'; base-uri 'none'`); the report-URI just
  collects violations for tuning.
- mTLS between frontend static origin and backend is in scope for a
  follow-up; not a gate blocker.

Exit: `testssl.sh` against the public endpoint returns A+; `curl -I`
shows HSTS; a deliberately-bad inline script is blocked and reported.

### Gate 3 — Distributed rate limiting

**Goal:** rate limiting survives multi-pod HA and doesn't require
sticky sessions.

Scope:
- Swap the in-process `RateLimitMiddleware` for a Redis-backed token
  bucket. Same interface; one file change.
  - Key: `rl:<tenant>:<prefix>:<client_ip>`
  - Algorithm: sliding window via Redis `ZADD` + `ZREMRANGEBYSCORE`
    (or `INCR + EXPIRE` for cheaper buckets).
- Tenant-aware budgets: `config.yaml` grows a `limits` section keyed
  by prefix and by tenant tier (`free`, `enterprise`).
- Backpressure headers: `X-RateLimit-Limit`, `X-RateLimit-Remaining`,
  `X-RateLimit-Reset`, in addition to `Retry-After`.
- Graceful degradation: if Redis is unreachable, log and fail *open*
  only for `env=dev`; in prod fail *closed* with 503 (configurable).

Exit: k6 script showing 2 pods behind a load balancer enforce a
shared 30/min budget without coordination overhead; the metric
`rate_limit_rejections_total` is scraped by Prometheus.

### Gate 4 — Secrets and rotation

**Goal:** no static secrets in a `.env` file on a running host.

Scope:
- Swap `pydantic-settings` file source for a secret-manager-backed
  source. Reference implementations:
  - AWS: Secrets Manager + IAM-IRSA on EKS
  - GCP: Secret Manager + Workload Identity on GKE
  - Azure: Key Vault + CSI driver on AKS
  - self-hosted: HashiCorp Vault with Kubernetes auth method
- Rotation:
  - `OPENAI_API_KEY` — quarterly, automated via API.
  - `JWT signing keys` — not applicable; we verify IdP-signed JWTs
    using the IdP's JWKS which rotates on its own.
  - `FALKOR_PASSWORD` — quarterly; blue/green reload via a rolling
    restart with `--requirepass`.
- Secret access audited: every `get_secret(name)` call logs actor +
  purpose; reviews in the SIEM.

Exit: chaos test rotates OpenAI and FalkorDB creds mid-traffic with
zero 5xx.

### Gate 5 — Storage HA + backup/restore

**Goal:** survive a host loss with RPO ≤5 minutes and RTO ≤15 minutes.

Scope:
- FalkorDB HA:
  - primary + replica with Redis Sentinel (or the FalkorDB cluster
    mode once GA).
  - AOF and RDB both on. `appendfsync everysec`.
- Backup:
  - Nightly RDB snapshot pushed to object storage.
  - Hourly AOF tail shipped to object storage (WAL-style).
- Restore runbook: `infra/runbooks/restore.md` with a dry-run pipeline
  that rebuilds a throwaway environment from the previous night.
- SQLite (users + shape registry):
  - Litestream replication to the same object store.
  - Documented fallback: if the SQLite plane is down, the service
    runs read-only (no new mutations) until restored.

Exit: drill documented in `infra/runbooks/restore.md`; a monthly
calendar event runs it.

### Gate 6 — Observability

**Goal:** production-grade "what is happening right now" visibility.

Scope:
- **Tracing:** OpenTelemetry SDK in the backend; traces flow through
  the LangGraph agent nodes with explicit span names (`nl2cypher.load_schema`,
  `nl2cypher.generate_cypher`, `nl2cypher.validate_cypher`,
  `nl2cypher.execute_cypher`). Exporter is OTLP → Tempo / Jaeger.
- **Metrics:** Prometheus `/metrics` endpoint behind cluster-internal
  auth. Core metrics:
  - `http_requests_total{route,method,status}`
  - `http_request_duration_seconds_bucket{route,method}`
  - `llm_tokens_total{agent,kind=prompt|completion|cached}`
  - `llm_latency_seconds_bucket{agent}`
  - `reasoner_runs_total{slug,outcome}`
  - `cypher_guardrail_rejections_total{reason}`
  - `rate_limit_rejections_total{prefix}`
- **Logs:** structured JSON already in place; add `trace_id` and
  `span_id` so logs join to traces. Ship to the SIEM.
- **Dashboards:** Grafana JSON in `infra/grafana/` for:
  - Request overview (rate, p50/p95/p99, error rate).
  - LLM panel (token rate, cache hit rate, cost estimate).
  - Reasoner panel (run count, duration, entailment delta).
  - Guardrail panel (bypass attempts by class).
- **Alerts:** PagerDuty-ready rules in `infra/alerts/` for:
  - 5xx rate > 1% for 5m.
  - Reasoner queue depth > 100 for 5m.
  - Cypher guardrail rejections > baseline + 3σ for 10m.
  - OpenAI 5xx or latency > 10s p95 for 5m.

Exit: a synthetic incident (e.g., kill a FalkorDB replica) shows a
red on the dashboard within 30s and a PagerDuty page within 2m.

### Gate 7 — Supply chain and runtime posture

**Goal:** CVE-free shipped artifacts; least-privilege at runtime.

Scope:
- **Dependency scanning:**
  - Renovate or Dependabot weekly PR for npm + Poetry.
  - `npm audit --omit=dev` and `poetry check` in CI, failing on
    any new high/critical.
- **Image scanning:**
  - Trivy on every image build, failing on `CRITICAL`.
  - Pin base images by digest, not tag.
- **SBOM:** CycloneDX SBOM published alongside each release image.
- **Kubernetes posture:**
  - `runAsNonRoot: true`, `readOnlyRootFilesystem: true`,
    `allowPrivilegeEscalation: false`, `seccompProfile:
    RuntimeDefault`, `capabilities.drop: [ALL]`.
  - NetworkPolicy: backend → falkordb + redis + openai-egress-proxy
    only. No outbound internet access except via the egress proxy.
  - PodDisruptionBudget for backend (minAvailable: N-1).
  - HorizontalPodAutoscaler on CPU + `/query/nl` RPS.
- **LLM egress proxy:**
  - Squid / Envoy with an allow-list: `api.openai.com`,
    `<azure endpoint>`, `<openrouter>`, `<ollama>` as configured.
  - Redaction rule: strip common PII patterns (email, phone, SSN) from
    outbound prompts unless the route opts in (`llm.allow_pii: true`).
- **Per-tenant quotas:** daily token ceiling enforced in the LLM
  client; 429 after the cap with a clear message.

Exit: image scan and CVE policies run in CI; the "no-internet" pod
test shows outbound requests succeed only for allow-listed hosts.

## Data retention and legal hold

- `prov` graph: retained **7 years** by default, configurable via
  `governance.retention.prov_years`. Legal hold flag freezes deletion
  for a subgraph (e.g., an ontology under regulatory review).
- `onto:<slug>:v<n>` snapshots: unlimited; user-triggered deletion
  only. Deletion writes a `:Activity` of its own.
- LLM prompts/completions: **not persisted** at the application layer
  by default. If a tenant opts in (for QA / fine-tuning), prompts are
  tokenized and PII-redacted before storage in a dedicated
  `llm_sessions` table with 90-day TTL.

## Multi-tenancy (post-gate-4, pre-GA)

MVP is single-tenant per deployment. The path to multi-tenant:

1. Every graph key prefixed with `tenant:<id>:onto:<slug>`. FalkorDB
   already supports many graph keys — it's a naming change, not a
   schema change.
2. `Identity` gains a `tenant_id` field, resolved from a JWT claim.
3. `require_role(...)` wraps an implicit tenant filter — a principal
   from tenant A cannot see tenant B's graphs even with the right
   role.
4. Tenant-scoped rate limits (Gate 3) and tenant-scoped LLM quotas
   (Gate 7).
5. Signed URLs for bulk export, scoped to tenant + ontology slug.

This is deliberately not part of the initial enterprise rollout;
single-tenant deployments are the common enterprise pattern (one
deployment per BU or per business entity).

## Compliance posture (what maps to what)

| Control family | Mechanism |
|---|---|
| Access control (SOC2 CC6.1) | `require_role(...)` + JWT + IdP group mapping (Gate 1) |
| Audit (SOC2 CC7.2) | PROV `:Activity` per mutation + SIEM stream (Gate 6) |
| Change mgmt (SOC2 CC8.1) | Git + PR reviews + CI gates (Gate 7) |
| Encryption in transit | TLS 1.3 at edge (Gate 2) |
| Encryption at rest | FalkorDB volume on encrypted EBS / Persistent Disk |
| Backup + DR (SOC2 CC7.5) | Litestream + AOF+RDB + restore drill (Gate 5) |
| Secrets mgmt | Secrets Manager / Vault (Gate 4) |
| Vulnerability mgmt | Trivy + Renovate + CI gates (Gate 7) |
| GDPR art. 17 (right to erasure) | `DELETE /ontologies/{slug}/individuals/{iri}` cascades to all graphs; LLM sessions auto-expire |
| GDPR art. 30 (records of processing) | PROV graph + export endpoint |
| HIPAA §164.312(b) (audit) | PROV graph, SIEM stream, 6-year retention profile |

These are mechanisms, not certifications. A certification pass
requires the customer's auditor and is not in scope of this doc.

## Frontend delivery (enterprise)

- Build artifact served as static assets from CDN; `next build && next
  export` or the standalone output trace.
- `Content-Security-Policy` from the edge, not the backend, so the
  static origin and the API origin can have different policies.
- Subresource Integrity on all inline scripts.
- `Permissions-Policy` disables camera, microphone, geolocation,
  payment — none are used by the app.
- Error reporting: Sentry (or equivalent) with scrubbing rules that
  strip PII from breadcrumbs.

## Operations

- **On-call runbook:** `infra/runbooks/` covers FalkorDB loss, OpenAI
  outage, JWT issuer outage, SHACL validation storm, reasoner loop.
- **Capacity planning:** baseline 1 pod handles 50 RPS mixed reads +
  2 RPS `/query/nl`; scale triggers are captured in the HPA spec.
- **Change management:** blue/green deploy with the new pods pulling
  the old schema summary cache (read-only), then flipping traffic.
  Reasoner runs are safe to duplicate across pods because the
  materialization step is idempotent.

## What is explicitly out of scope for the enterprise phase

- **SPARQL endpoint parity.** NL→Cypher and TTL export cover the
  enterprise use cases; a full SPARQL compiler is post-GA.
- **ELK / HermiT.** JVM-based reasoners remain deliberately excluded;
  OWL-RL covers hub/spoke entailment for the target personas.
- **Inline fine-tuning.** The product ingests OpenAI-compatible APIs;
  customer fine-tuned models are routed via `base_url` + a custom
  model ID, but the repo does not host a fine-tuning pipeline.
- **Custom SSO protocol implementations** beyond what the IdP already
  offers (OIDC, SAML). If a customer is still on LDAP/Kerberos, an
  IdP bridge (Auth0, Okta, Ping) is the integration point — not this
  app.

## Gate order summary

```
1. Identity (JWT / SSO)
   └─▶ 2. Transport (TLS + CSP report-URI)
          └─▶ 3. Distributed rate limiting
                 └─▶ 4. Secrets + rotation
                        └─▶ 5. Storage HA + backup/restore
                               └─▶ 6. Observability (OTel + Prom + Grafana)
                                      └─▶ 7. Supply chain + K8s posture
```

Gates 1–3 unblock any external-facing rollout. Gates 4–7 harden it
for the regulated / audited customer.
