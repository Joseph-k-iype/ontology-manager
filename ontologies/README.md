# Seed ontologies

Place ontology files here. `make seed` ingests anything listed under `ontologies.seeds` in `config.yaml`.

## Bundled

- **gist** — the default business upper ontology. Download from <https://github.com/semanticarts/gist> and drop `gistCore.ttl` (or the full release `.ttl`) here as `gist.ttl`.
- **skos-core.ttl** — W3C SKOS core vocabulary. Fetch from <https://www.w3.org/2009/08/skos-reference/skos.rdf> (or `skos.ttl` variant) and save here.
- **prov-o.ttl** — W3C PROV-O. Fetch from <https://www.w3.org/ns/prov.ttl>.

## Optional hubs

- **bfo-2020.ttl** — Basic Formal Ontology, rigorous upper ontology. Download from <http://purl.obolibrary.org/obo/bfo/2020/bfo-2020.owl> (convert to TTL with `rdflib` or `ROBOT`).

## Sample domain spokes (included)

Four deep, hand-authored fixtures are checked into this folder so you can exercise the full stack — reasoner, SHACL validation, alignment canvas, NL→Cypher — without hunting for third-party ontologies. Each one uses 6–8 level `rdfs:subClassOf` chains, `owl:Restriction` of every flavor (`someValuesFrom`, `allValuesFrom`, `minCardinality`, `cardinality`, `hasValue`), `owl:equivalentClass` via `owl:intersectionOf`, `owl:disjointWith` on polar concepts, `owl:inverseOf` pairs, property characteristics (`owl:TransitiveProperty`, `owl:FunctionalProperty`), a SKOS `ConceptScheme`, and a handful of named individuals so queries return something visible.

| File | Domain | Shape | Highlights |
|---|---|---|---|
| [`fibo-lite.ttl`](fibo-lite.ttl) | Finance | FIBO-inspired | `Party → LegalEntity → Organization → FinancialInstitution → DepositoryInstitution → Bank → CommercialBank` (8 levels); `Security`, `Bond`, `Option`, `Mortgage`; `BrokerDealer` defined via `intersectionOf`; inverse pairs `hasBorrower`/`borrows`, `issuedBy`/`issues`; SKOS `InstrumentTaxonomy`. |
| [`iot-assets.ttl`](iot-assets.ttl) | Industrial IoT / digital twin | Spatial + asset mereology | `SpatialThing → Site → IndustrialSite → Plant`; `Building → Floor → Room`; `Asset → Equipment → Machine → RotatingMachine → Pump → CentrifugalPump`; `SmartMeter` via `intersectionOf`; transitive `locatedIn`, `contains`, `hasPart`; `Sensor` disjoint from `Actuator`; alarm/maintenance events. |
| [`clinical-care.ttl`](clinical-care.ttl) | Healthcare | Patient + anatomy + condition | `Person → Patient`, `Clinician → Physician → Specialist → Cardiologist`; `HighRiskPatient` via `intersectionOf` with `hasDiagnosis some CriticalCondition`; `Heart subClassOf (partOfSystem value CardiovascularSystem)`; multi-typing `MyocardialInfarction` as Cardiac + Acute + Critical; ICD-10 lite `SKOS ConceptScheme`. |
| [`supply-chain.ttl`](supply-chain.ttl) | Manufacturing / supply chain | Materials + BOM + supplier network | `RawMaterial → Metal → FerrousMetal → Steel → StainlessSteel`; `Part → Component`, `Part → SubAssembly`, `Part → Assembly → FinishedGood → ConsumerProduct → Vehicle → Automobile`; `OEM` via `intersectionOf`; transitive `hasPart`/`partOf`; inverse `supplies`/`suppliedBy`, `produces`/`producedBy`; UNSPSC-lite SKOS. |

### What to do with them

- **Import via UI.** Log in as `architect@example.com`, go to `/ontologies/new`, upload any of the TTL files, mark it as a spoke, pick `gist` as the hub. The class tree should render immediately.
- **Try the alignment canvas.** At `/alignments?hub=gist&spoke=<slug>` the suggester will shortlist via embeddings and the `alignment_rerank` LangGraph agent will rerank — this is where the deep hierarchy pays off.
- **Run SHACL.** Author a shape against e.g. `:HighRiskPatient` or `:OEM` and use `/ontologies/<slug>/validate`.
- **NL queries.** Try `"list every CentrifugalPump located in plant-hou-01"` or `"which components does pcb-ecu-01 use?"` on `/query` — the `nl2cypher` agent will produce read-only Cypher against the LPG.

### Auto-seed

To have `make seed` load any of these on first boot, add them under `ontologies.seeds` in `config.yaml`, for example:

```yaml
ontologies:
  seeds:
    - path: ontologies/gist.ttl
      slug: gist
      role: hub
    - path: ontologies/supply-chain.ttl
      slug: supply-chain
      role: spoke
      hub: gist
```

## Custom spokes

Drop any Turtle / RDF-XML / JSON-LD file here and reference it in `config.yaml` under `ontologies.seeds`, or import it at runtime via the UI (`/ontologies/new`).
