# RDF → LPG Mapping

**Status:** authoritative. Every module in `backend/app/rdf_bridge/` obeys this document. Change the spec first, then the code. The round-trip test suite (`backend/tests/unit/test_rdf_bridge.py`) is the gate: `rdflib.compare.isomorphic(original, export_of(import_of(g)))` must hold for every construct.

FalkorDB is Cypher-only labeled-property graph with no native RDF/SPARQL. This document defines how every RDF, OWL, and SKOS construct we support is represented as FalkorDB nodes, labels, edges, and properties.

---

## 0. Conventions

- **Primary key:** every node has an `iri: string` (full IRI, never a prefix form). Prefix expansion is a concern of the API/UI layer only. `iri` is indexed per graph.
- **Labels:** Cypher labels carry structural intent (`Class`, `ObjectProperty`, `Individual`, `Concept`, `Restriction`, `Activity`, `Entity`). Multi-labeling is used to combine (e.g., `:Individual:Person`).
- **Provenance on every edge:** edges carry `source` (originating graph IRI), `inferred: bool`, `inferredBy: activityIri | null`.
- **Named graphs:** one FalkorDB graph key per ontology, named `onto:<slug>`. Two additional special graphs exist:
  - `alignment` — cross-ontology alignment edges only.
  - `prov` — PROV-O `Activity` nodes and their relationships to mutated entities.
- **Invariant:** for every supported construct `X` and every ontology graph `G`, `isomorphic(G, export(import(G))) == True`.

---

## 1. `owl:Class`

| Aspect | Representation |
|---|---|
| Label(s) | `:Class` |
| Properties | `iri`, `label` (en mirror for fast `WHERE`), `comment`, `definition`, `deprecated: bool`, `namespace`, `labels: [{lang, value}]` |
| Created by | `rdf:type owl:Class` assertion in source graph |

Example:
```cypher
MERGE (c:Class {iri: "https://w3id.org/semanticarts/ns/ontology/gist/Person"})
  SET c.label = "Person",
      c.labels = [{lang: "en", value: "Person"}],
      c.definition = "A human being.",
      c.namespace = "https://w3id.org/semanticarts/ns/ontology/gist/";
```

## 2. `rdfs:subClassOf`

| Aspect | Representation |
|---|---|
| Edge | `(:Class)-[:SUBCLASS_OF {inferred, source, inferredBy}]->(:Class)` |
| Inference | Transitive closure materialized by OWL-RL and written back with `inferred: true`. Direct assertions carry `inferred: false`. |

## 3. `owl:equivalentClass`

| Aspect | Representation |
|---|---|
| Edge | `(:Class)-[:EQUIVALENT_CLASS {bidirectional: true}]->(:Class)` |
| Storage | Stored once; queries traverse in both directions. |
| Inference | Reasoner materializes reciprocal `SUBCLASS_OF` pair with `inferred: true`. |

## 4. `owl:disjointWith`

| Aspect | Representation |
|---|---|
| Edge | `(:Class)-[:DISJOINT_WITH]->(:Class)` |
| Storage | Symmetric — stored both directions explicitly to avoid bidirectional traversal cost. |

## 5. `owl:ObjectProperty` / `owl:DatatypeProperty`

| Aspect | Representation |
|---|---|
| Label(s) | `:ObjectProperty` or `:DatatypeProperty` |
| Properties | base Class props + `domain: [iri]`, `range: [iri]`, `functional: bool`, `inverseFunctional: bool`, `symmetric: bool`, `transitive: bool` |
| Edges | Domain and range materialized as `(:Property)-[:DOMAIN]->(:Class)` and `(:Property)-[:RANGE]->(:Class\|:Datatype)` for fast traversal. |

## 5a. Object-property assertions between individuals

When `(a, p, b)` is asserted with `p` typed `owl:ObjectProperty` and both `a`, `b` are individuals, the LPG representation is:

```
(:Individual {iri:a})-[:REL {property: pIri, source, inferred, inferredBy}]->(:Individual {iri:b})
```

A single `:REL` edge type carries the property IRI as a property. This keeps the label vocabulary bounded (avoids one label per property) and still allows per-property filtering via `WHERE r.property = $iri`.

## 6. `owl:inverseOf`

| Aspect | Representation |
|---|---|
| Edge | `(:ObjectProperty)-[:INVERSE_OF]->(:ObjectProperty)` |
| Inference | When `(a p b)` is asserted and `p INVERSE_OF q`, reasoner materializes `(b q a)` with `inferred: true`. |

## 7. `owl:Restriction` (anonymous class axiom)

Represented as an anonymous `:Restriction` node.

| Property | Values |
|---|---|
| `kind` | `someValuesFrom` \| `allValuesFrom` \| `minCardinality` \| `maxCardinality` \| `exactCardinality` \| `hasValue` |
| `onProperty` | property IRI |
| `filler` | class IRI or literal |
| `min`, `max` | int, when applicable |

Attached via `(:Class)-[:SUBCLASS_OF]->(:Restriction)`.

Blank-node IRI is deterministic: `urn:bn:<uuid5(ns=graphIri, name=canonicalSerialization)>` where `canonicalSerialization` is the N-Triples form of the restriction with the bnode replaced by `_:X`. This dedupes the same restriction across re-imports.

## 8. `rdf:type` (individual → class)

| Aspect | Representation |
|---|---|
| Label(s) | `:Individual` + a second label equal to the Cypher-sanitized local name of each class (e.g. `:Individual:Person`). Multi-typing yields multiple secondary labels. |
| Edges | `(:Individual)-[:INSTANCE_OF]->(:Class)`, one per asserted type. |
| Property | `classes: [iri]` array mirrors the edges for fast lookup without traversal. |

## 9. Datatype property values (literals)

**Rule (non-negotiable):** literals are never stored as separate `:Literal` nodes. They are always inlined as properties on the subject node.

**Storage constraint:** FalkorDB node properties accept only primitive types and arrays of primitives. **Arrays of maps are not supported.** We therefore store structured literal records as **JSON-encoded strings** on a single field per subject:

- `literalsJson: string` — JSON array of `{property, value, datatype, lang}` objects, one per datatype-property assertion on the subject.
- `labelsJson: string` — JSON array of `{value, datatype, lang}` objects, one per `rdfs:label` assertion.

Example:
```cypher
SET i.literalsJson = '[{"property":"https://example.com/ns/name","value":"Alice","datatype":null,"lang":"en"},{"property":"https://example.com/ns/joinedOn","value":"2024-01-15","datatype":"http://www.w3.org/2001/XMLSchema#date","lang":null}]'
```

**Fast-path scalar mirrors** (always derivable from `labelsJson` — kept for fast WHERE clauses):
- `label: string` — the en (or first available) language value of `rdfs:label`.

SKOS `prefLabels` and `altLabels` on `:Concept` nodes follow the same JSON-encoding convention: `prefLabelsJson`, `altLabelsJson`.

**Rationale for a single consolidated JSON field** instead of one property per local name:
- IRIs preserve full fidelity on round-trip (two datatype properties can share a local name).
- Cypher MATCH on a literal value uses `JSON_PATH` or application-side filtering; the UI layer handles this.

## 10. Language-tagged strings (`rdf:langString`)

Represented as `{value, lang}` objects within the array form of section 9. Any field that typically has multiple languages (e.g., `rdfs:label`, `skos:prefLabel`) uses the array form.

## 11. `skos:Concept`

| Aspect | Representation |
|---|---|
| Label(s) | `:Concept` (plus `:Class` if also typed as `owl:Class`) |
| Properties | `iri`, `prefLabels: [{lang, value}]`, `altLabels: [{lang, value}]`, `definition`, `notation`, `inScheme: iri`, `scopeNote`, `example` |

## 12. `skos:broader` / `skos:narrower` / `skos:related`

| Aspect | Representation |
|---|---|
| Edges | `(:Concept)-[:BROADER]->(:Concept)`, `(:Concept)-[:RELATED]->(:Concept)` |
| `narrower` | **Not stored.** Computed as inverse of `BROADER` at query time. Write-side accepts it and inverts to `BROADER`. |

## 13. `skos:prefLabel` / `skos:altLabel`

Inlined as arrays on the `:Concept` node (see section 11). No separate nodes.

**On `:Class`, `:ObjectProperty`, `:DatatypeProperty` nodes**, `skos:prefLabel` and `skos:altLabel` are also preserved as JSON-encoded record arrays (`prefLabelsJson`, `altLabelsJson`) — real-world ontologies routinely attach SKOS labels to classes and properties as annotation metadata, so the mapping must preserve them to satisfy the round-trip invariant.

## 14. `skos:exactMatch` / `skos:closeMatch` / `skos:broadMatch` / `skos:narrowMatch`

Cross-ontology alignment. Stored in the special `alignment` graph key.

```cypher
(:Concept {iri: "onto1:..."})
  -[:EXACT_MATCH {
       sourceGraph: "onto:onto1",
       targetGraph: "onto:onto2",
       confidence: 1.0,
       assertedBy: "user:alice",
       assertedAt: datetime(),
       reviewStatus: "approved"
     }]-> (:Concept {iri: "onto2:..."})
```

`CLOSE_MATCH`, `BROAD_MATCH`, `NARROW_MATCH` follow the same pattern.

## 15. Named graphs

One FalkorDB graph key per ontology: `onto:<slug>`. Quads `(s, p, o, g)` route to graph key `g`. The `alignment` and `prov` graphs are special-cased per sections 14 and 17.

Cross-graph queries are application-layer joins; FalkorDB has no native federation.

## 16. Blank nodes

Deterministic IRI: `urn:bn:<uuid5(ns=graphIri, name=canonicalTripleBlock)>` where `canonicalTripleBlock` is the lexicographically sorted N-Triples serialization of the block in which the blank node appears as subject or object, with the bnode replaced by `_:X`.

Stored as:
- `iri` property (the URN above)
- `isBlank: true` flag

This gives round-trip identity across re-imports of the same source document.

## 17. Provenance (PROV-O)

Every mutation (import, edit, inference, validation, alignment) emits a PROV-O `Activity` node in the dedicated `prov` graph:

```cypher
CREATE (a:Activity {
  iri: "urn:activity:<uuid>",
  type: "Import" | "Edit" | "Inference" | "Validation" | "Alignment",
  startedAt: datetime(),
  endedAt: datetime(),
  actor: "user:alice",
  description: "…"
});
```

Mutated entities carry `(:Entity)-[:WAS_GENERATED_BY]->(:Activity)` and derived entities carry `-[:WAS_DERIVED_FROM]->(:Entity)` edges.

**Fast-path for inferred edges:** inferred edges also carry `inferredBy: activityIri` inline so the full `Activity` node can be joined only when needed.

## 18. RDF datatypes

Preserved verbatim as the `datatype` field inside the `{value, datatype, lang}` object form (section 9). `xsd:dateTime`, `xsd:date`, `xsd:decimal`, `xsd:boolean`, `xsd:integer`, `xsd:anyURI`, `xsd:string`, and `rdf:langString` are covered by the round-trip suite. Precision must not degrade on round-trip.

---

## 19. Cypher-sanitized local name

The second label on `:Individual` nodes (section 8) must be a valid Cypher identifier. Rule: take the IRI's local name (after `#` or the last `/`), strip characters outside `[A-Za-z0-9_]`, prepend `_` if the first character is a digit. Store the original IRI in `classes[]` and in the `:INSTANCE_OF` edge.

## 20. Index migrations

On boot, the backend ensures these FalkorDB indexes exist per ontology graph:

- `CREATE INDEX ON :Class(iri)`
- `CREATE INDEX ON :ObjectProperty(iri)`
- `CREATE INDEX ON :DatatypeProperty(iri)`
- `CREATE INDEX ON :Individual(iri)`
- `CREATE INDEX ON :Concept(iri)`
- `CREATE INDEX ON :Restriction(iri)`
- `CREATE VECTOR INDEX FOR (c:Class) ON (c.embedding)` with dims from `embeddings.dimensions` in `config.yaml`
- `CREATE VECTOR INDEX FOR (c:Concept) ON (c.embedding)` same dims

Migrations are idempotent — no-op if indexes already exist.

## 21. What is explicitly **NOT** supported (MVP)

- `owl:AllDifferent` / `owl:AllDisjointClasses` — expand to pairwise `DIFFERENT_FROM` / `DISJOINT_WITH` on import.
- `owl:hasKey` — stored but not enforced.
- RDF reification (`rdf:Statement`) — use RDF-star semantics via edge properties if needed (post-MVP).
- Punning (same IRI as both class and property) — rejected at import with a validation error.
- OWL Full constructs — only OWL 2 DL / EL / RL-expressible axioms are supported; anything else is imported as best-effort and flagged in the `ValidationReport`.
