# User journeys

This document walks the five personas that drive Semantic Utility through
the product end-to-end. Each journey lists the screens visited, the
backend endpoints hit, the role required, and the signals that prove the
journey succeeded. Sequence diagrams show the agent + reasoner + SHACL
machinery behind the UI.

Related:
- [`README.md`](../README.md) — per-persona quickstart
- [`SECURITY.md`](../SECURITY.md) — role matrix and threat model
- [`shared/RDF_LPG_MAPPING.md`](../shared/RDF_LPG_MAPPING.md) — RDF→LPG contract

## The five personas

| Persona | Role (RBAC) | Primary job |
|---|---|---|
| Ontology Architect | `architect` | Import spokes, align them to the hub, design the semantic layer |
| Domain SME | `sme` | Author individuals against SHACL-driven forms |
| Data Steward | `steward` | Author SHACL shapes, validate, snapshot versions, audit |
| App Developer | `developer` | NL → Cypher read-only queries for downstream systems |
| Executive / Browser | `browser` | Read-only dashboards and exports |

RBAC overview:

```mermaid
flowchart LR
    subgraph Roles
      A["architect"]
      S["sme"]
      T["steward"]
      D["developer"]
      B["browser"]
    end
    A -->|"write"| ONTO["Ontology CRUD"]
    A -->|"write"| ALIGN["Alignments"]
    S -->|"write"| IND["Individuals"]
    T -->|"write"| SHAPES["SHACL shapes"]
    T -->|"write"| VER["Versions"]
    D -->|"read and NL"| Q["query workbench"]
    B -->|"read"| ALL["all read endpoints"]
    A --> SHAPES
    A --> VER
```

Everyone can read; only the roles listed above can write.

---

## Journey 1 — Ontology Architect: import a spoke, align it to the hub

**Role:** `architect` · **Screens:** `/ontologies`, `/ontologies/new`,
`/ontologies/{slug}/classes`, `/alignments` · **Success:** the spoke
class re-parents under a hub class after accepting a suggestion; the
reasoner materializes transitive `SUBCLASS_OF` edges; export round-trips.

```mermaid
journey
    title Architect onboards a new spoke
    section Discover
      Open ontologies list: 5: Architect
      Review hub and spoke badges: 4: Architect
    section Import
      Upload acme-sales.ttl: 5: Architect
      Watch class tree render: 5: Architect
    section Align
      Open alignment canvas: 5: Architect
      Load suggestions — embedding and rerank: 4: Architect, System
      Accept top suggestion — A key: 5: Architect
    section Verify
      Reasoner runs debounced: 3: System
      Inspect materialized edges: 4: Architect
      Export merged view as TTL: 5: Architect
```

### Sequence: suggestion → accept → reason → export

```mermaid
sequenceDiagram
    autonumber
    participant UI as alignments_page
    participant API as FastAPI
    participant Emb as Embedding_shortlist
    participant Agent as alignment_rerank_graph
    participant OpenAI
    participant Falkor as FalkorDB_onto_and_alignment
    participant Reas as OWL_RL_reasoner

    UI->>API: GET alignments suggestions hub gist spoke acme-sales
    API->>Falkor: fetch Class embeddings HNSW top-20
    Falkor-->>API: 20 candidate IRIs
    API->>Agent: rerank spokeClass, candidates 20
    Agent->>OpenAI: chat.completions gpt-5 temp 0.0
    OpenAI-->>Agent: ranked 10 with justifications
    Agent->>Agent: parse and filter against shortlist
    Agent-->>API: ranked top 10
    API-->>UI: suggestions JSON

    UI->>API: POST alignments, accept top suggestion
    API->>Falkor: MERGE EQUIVALENT_CLASS in alignment graph
    API->>Falkor: write Activity in prov graph
    API-->>UI: 201 Created

    Note over Reas: debounced 500ms per ontology
    Reas->>Falkor: load onto acme-sales plus gist overlay
    Reas->>Reas: owlrl DeductiveClosure expand
    Reas->>Falkor: write entailed edges, inferred true
    Reas->>Falkor: append Activity in prov graph

    UI->>API: GET export format turtle include inferred true
    API->>Falkor: read onto acme-sales
    API-->>UI: text turtle, round-trip safe
```

### Endpoints touched

| Step | Method + path | Role gate |
|---|---|---|
| Upload spoke | `POST /api/v1/ontologies/import` | `architect` |
| List classes | `GET /api/v1/ontologies/{slug}/classes?tree=true` | any |
| Suggestions | `GET /api/v1/alignments/suggestions` | any (rate-limited 20/min) |
| Accept | `POST /api/v1/alignments` | `architect` |
| Reason | `POST /api/v1/ontologies/{slug}/reason` | `architect` |
| Export | `GET /api/v1/ontologies/{slug}/export` | any |

### Common pitfalls

- **Uploading >50 MiB** returns HTTP 413. Split the file or use the
  streaming TTL loader.
- **Suggestions are empty** usually means embeddings haven't been
  generated yet. `POST /api/v1/alignments/embed` seeds them.
- **Inference doesn't appear** until the debounce window (500ms) closes.
  Force with `POST /api/v1/ontologies/{slug}/reason`.

---

## Journey 2 — Domain SME: author a new individual

**Role:** `sme` · **Screens:** `/ontologies/{slug}/individuals`,
`/ontologies/{slug}/individuals/new` · **Success:** the form rendered
from SHACL `dash:PropertyShape` metadata accepts valid data and rejects
invalid data inline.

```mermaid
sequenceDiagram
    autonumber
    participant UI as individuals_new_page
    participant API as FastAPI
    participant SHACL as pyshacl
    participant Falkor as FalkorDB_onto_and_prov

    UI->>API: GET shapes, load PropertyShapes
    API-->>UI: shapes JSON with targetClass, path, datatype, cardinality
    UI->>UI: render shadcn form from shapes
    UI->>API: POST individuals with payload
    API->>Falkor: write Individual INSTANCE_OF Class, props
    API->>SHACL: validate_subgraph individual_iri
    alt conforms
      SHACL-->>API: conforms true
      API->>Falkor: append Activity in prov
      API-->>UI: 201 Created
    else not conforms
      SHACL-->>API: violations
      API->>Falkor: rollback the individual
      API-->>UI: 422 with resultPath and message
      UI->>UI: attach errors to matching form fields
    end
```

### Minimal happy path

1. Pick a class from the tree at `/ontologies/acme-sales/classes`.
2. Click **Add individual**.
3. The form renders from the SHACL shapes that target that class.
4. Fill required fields; optional ones hint their SHACL constraint.
5. Submit. On `201`, the SME lands on the browse page for that class.
6. Every success writes a PROV `:Activity` with `actor = <sme email>`
   to the `prov` graph — visible later at `/ontologies/{slug}/activities`.

### Field types

| SHACL PropertyShape → | UI control |
|---|---|
| `sh:datatype xsd:string` + `sh:maxCount 1` | single-line input |
| `sh:datatype xsd:string` + `sh:maxCount > 1` | repeatable input |
| `sh:datatype xsd:dateTime` | date-time picker |
| `sh:in (...)` | select |
| `sh:class <iri>` | IRI autocomplete scoped to instances of that class |
| `sh:pattern "..."` | regex-validated input with inline message |

### Role trade-offs

SMEs cannot edit the class hierarchy or the shapes that drive their
forms — that is an architect or steward concern. The separation keeps
the authoring UX narrow and auditable.

---

## Journey 3 — Data Steward: author a shape, validate, snapshot

**Role:** `steward` · **Screens:** `/ontologies/{slug}/shapes`,
`/ontologies/{slug}/validate`, `/ontologies/{slug}/versions` ·
**Success:** a new shape catches existing bad data; the steward
snapshots a version; the diff against the previous version is visible.

```mermaid
flowchart LR
    A["Open shapes editor"] --> B{"Form or raw TTL?"}
    B -->|"Form"| C["Pick targetClass and path and constraint"]
    B -->|"Raw TTL"| D["Paste shape graph"]
    C --> E["PUT shapes"]
    D --> E
    E --> F["POST validate"]
    F --> G{"conforms?"}
    G -->|"no"| H["Review violations table"]
    H --> I["Fix via individuals or tighten shape"]
    I --> F
    G -->|"yes"| J["POST versions — name pre-migration-v1"]
    J --> K["GET versions a diff b"]
    K --> L["Review added, removed, changed triples"]
```

### Endpoint detail

| Step | Method + path | Role gate | Notes |
|---|---|---|---|
| Load shapes | `GET /shapes` | any | |
| Upsert shape | `PUT /shapes` | `architect`, `steward` | body is SHACL TTL |
| Delete shape | `DELETE /shapes/{id}` | `architect`, `steward` | |
| Validate | `POST /validate` | any | returns `ValidationReport` |
| Snapshot | `POST /versions` | `architect`, `steward` | copies `onto:<slug>` → `onto:<slug>:v<n>` |
| Diff | `GET /versions/{a}/diff/{b}` | any | structural diff |
| Delete version | `DELETE /versions/{id}` | `architect`, `steward` | also trims prov records |

### What a validation report looks like

```json
{
  "conforms": false,
  "results": [
    {
      "focusNode": "http://acme.example/individual/cust-42",
      "resultPath": "http://acme.example/ontology/hasEmail",
      "sourceShape": "http://acme.example/shapes/CustomerEmail",
      "resultSeverity": "sh:Violation",
      "message": "Value does not match pattern '^[^@]+@[^@]+$'"
    }
  ]
}
```

The steward fixes the offending individuals via `/individuals/<iri>` or
loosens the shape. Either way, no silent mutations: every change emits a
PROV `:Activity`.

---

## Journey 4 — App Developer: NL → Cypher, edit, save

**Role:** `developer` · **Screens:** `/query` · **Success:** a
natural-language question produces valid, read-only Cypher whose results
match expectations; a write-style query is rejected at the guardrail.

```mermaid
stateDiagram-v2
    [*] --> LoadSchema
    LoadSchema: load_schema<br/>cached summary, ~4k tokens
    LoadSchema --> Generate
    Generate: generate_cypher<br/>OpenAI chat, temp 0.1
    Generate --> Validate
    Validate: validate_cypher<br/>strip comments, split stmts,<br/>mask literals, deny regex
    Validate --> Execute: ok
    Validate --> Fix: invalid and attempts under 2
    Fix: fix_cypher<br/>feedback is error message
    Fix --> Validate
    Execute: execute_cypher<br/>FalkorDB, 5s timeout,<br/>LIMIT injected
    Execute --> Format
    Format: return cypher, results, explanation
    Format --> [*]
    Validate --> Fail: attempts equals 2
    Fail --> [*]
```

### Rate limits (developer sees these first)

- `POST /api/v1/query/nl` — **30/min** per client IP
- `POST /api/v1/query/cypher` — **30/min** per client IP

Exceeded returns HTTP 429 with a `Retry-After` header.

### Adversarial prompt → what the guardrail does

```text
User prompt: "Delete every class whose label contains 'old'."

LLM output:     MATCH (c:Class) WHERE c.label CONTAINS 'old' DETACH DELETE c
Guardrail:      rejects — /\bDELETE\b/ matches after literal-masking

User prompt: "List classes labelled 'DELETE FROM USERS'."

LLM output:     MATCH (c:Class) WHERE c.label = 'DELETE FROM USERS' RETURN c
Guardrail:      accepts — the DELETE inside the literal is masked before
                the regex runs, so the deny pattern doesn't fire
```

Full list of bypasses the guardrail covers:
comment-hiding (`/* … */`, `//`, `#`), multi-statement (`; CREATE …`),
`CALL` procedures (hard-deny), `LOAD CSV`, `FOREACH`, `USING PERIODIC
COMMIT`, backtick-escaped keywords. See
[`backend/tests/unit/test_cypher_guardrail.py`](../backend/tests/unit/test_cypher_guardrail.py).

### What the developer sees in the UI

1. NL prompt at the top.
2. Generated Cypher (editable) below.
3. Results table + mini React Flow graph for path queries.
4. "Save as named view" → exposes it as a fixed JSON endpoint for the
   caller's own ETL. (Saved views are still read-only and still run
   through the guardrail on execution.)

---

## Journey 5 — Executive / Browser: dashboard and export

**Role:** `browser` · **Screens:** `/`, `/ontologies`,
`/ontologies/{slug}/activities` · **Success:** the executive understands
health and scope at a glance without writing anything.

```mermaid
flowchart TB
    A["Open dashboard"] --> B["See counts"]
    B --> B1["Ontologies<br/>hub vs spoke"]
    B --> B2["Open alignments<br/>awaiting review"]
    B --> B3["Recent validation failures"]
    B --> B4["Last 10 activities"]
    A --> C["Pick an ontology tile"]
    C --> D["Filtered class tree<br/>react-arborist"]
    D --> E["Hover class — definition and aligned hub concept"]
    C --> F["Download TTL<br/>or JSON-LD"]
    A --> G["Activities log<br/>who did what"]
```

### What the executive can and cannot do

| Can | Cannot |
|---|---|
| Read every ontology, shape, alignment, version, and activity | Create, edit, or delete anything |
| Trigger an export (`GET /export`) | Trigger a reasoner run |
| Run an NL query at `/query` (read-only path) | Save the result as a named view |
| View the activities feed | See secrets or raw `.env` |

Every read endpoint is gated behind `current_identity`, so even
"public" reads are attributable in the logs if the deployer wires
JWT through.

---

## End-to-end map: feature → endpoint → role

```mermaid
flowchart LR
    subgraph Architect
      I1["Import TTL"] --> E1["POST ontologies import"]
      I2["Classes CRUD"] --> E2["POST ontologies slug classes"]
      I3["Properties CRUD"] --> E3["POST ontologies slug object-properties"]
      I4["Alignments"] --> E4["POST alignments"]
      I5["Suggestions"] --> E5["GET alignments suggestions"]
      I6["Embed batch"] --> E6["POST alignments embed"]
      I7["Reason"] --> E7["POST ontologies slug reason"]
    end
    subgraph SME
      I8["Author individuals"] --> E8["POST ontologies slug individuals"]
    end
    subgraph Steward
      I9["Shapes CRUD"] --> E9["PUT ontologies slug shapes"]
      I10["Validate"] --> E10["POST ontologies slug validate"]
      I11["Versions"] --> E11["POST ontologies slug versions"]
      I12["Diff"] --> E12["GET ontologies slug versions a diff b"]
    end
    subgraph Developer
      I13["NL query"] --> E13["POST query nl"]
      I14["Raw Cypher"] --> E14["POST query cypher"]
    end
    subgraph Browser
      I15["Dashboard"] --> E15["GET ontologies"]
      I16["Activities"] --> E16["GET ontologies slug activities"]
      I17["Export"] --> E17["GET ontologies slug export"]
    end
```

---

## First run checklist

Use this as the smoke test after `make up` on a fresh checkout:

- [ ] `GET /api/v1/ontologies` returns `gist`, `skos-core`, `prov-o`.
- [ ] Import `ontologies/fixtures/acme-sales.ttl` as role `architect`.
- [ ] `/alignments?hub=gist&spoke=acme-sales` lists ≥10 suggestions
      within 2s.
- [ ] Accept one → reasoner emits new `SUBCLASS_OF` with
      `inferred=true`.
- [ ] Author an individual as `sme` — SHACL-driven form renders.
- [ ] Violate a shape deliberately — inline 422 with `resultPath`.
- [ ] Snapshot a version as `steward`; diff it against pre-snapshot.
- [ ] Ask `/query` "Show Subscriptions expiring in 30 days" as
      `developer` — Cypher is editable, LIMIT is injected.
- [ ] Try `DETACH DELETE` in the Cypher editor — rejected.
- [ ] Dashboard as `browser` renders all counts and activity feed.
