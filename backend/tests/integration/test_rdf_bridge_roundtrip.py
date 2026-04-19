"""Phase 2 round-trip gate.

For every construct covered by RDF_LPG_MAPPING.md, assert
`isomorphic(original, export(import(original)))`. Each test targets one
construct so a regression in any single area fails a specific test.

The fixture graphs are intentionally kept small so that isomorphism
failures produce readable diffs.
"""

from __future__ import annotations

import pytest
from rdflib import Graph
from rdflib.compare import graph_diff, isomorphic, to_isomorphic

from app.falkor.client import FalkorClient
from app.rdf_bridge.mapper import RDFToLPGMapper
from app.rdf_bridge.parser import parse_rdf_string
from app.rdf_bridge.serializer import LPGToRDFSerializer


async def _roundtrip(falkor_client: FalkorClient, graph_key: str, ttl: str) -> tuple[Graph, Graph]:
    original = parse_rdf_string(ttl, format="turtle")
    mapper = RDFToLPGMapper(falkor_client)
    serializer = LPGToRDFSerializer(falkor_client)
    await falkor_client.drop_graph(graph_key)
    await mapper.import_graph(graph_key, original, source="test")
    exported = await serializer.serialize(graph_key)
    return original, exported


def _assert_isomorphic(original: Graph, exported: Graph) -> None:
    if isomorphic(to_isomorphic(original), to_isomorphic(exported)):
        return
    _, in_first, in_second = graph_diff(original, exported)
    missing = in_first.serialize(format="turtle") if len(in_first) else "(none)"
    extra = in_second.serialize(format="turtle") if len(in_second) else "(none)"
    raise AssertionError(
        "Round-trip lost information.\n"
        f"Missing from exported (expected but not emitted):\n{missing}\n\n"
        f"Extra in exported (emitted but not in original):\n{extra}"
    )


# --- 1. Classes + labels + comment + subClassOf + individuals (Phase 1) -------

CLASS_TTL = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:Customer a owl:Class ;
    rdfs:label "Customer"@en ;
    rdfs:comment "A buyer."@en .

ex:Product a owl:Class ;
    rdfs:label "Product"@en .

ex:Subscription a owl:Class ;
    rdfs:subClassOf ex:Product ;
    rdfs:label "Subscription"@en .

ex:alice a ex:Customer ;
    rdfs:label "Alice"@en .
"""


@pytest.mark.asyncio
async def test_classes_subclass_individuals_roundtrip(falkor_client: FalkorClient) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-classes", CLASS_TTL)
    _assert_isomorphic(original, exported)


# --- 2. equivalentClass + disjointWith ----------------------------------------

EQUIV_TTL = """
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:Person a owl:Class .
ex:Human a owl:Class ;
    owl:equivalentClass ex:Person .
ex:Robot a owl:Class ;
    owl:disjointWith ex:Person .
"""


@pytest.mark.asyncio
async def test_equivalent_class_and_disjoint_with_roundtrip(
    falkor_client: FalkorClient,
) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-equiv", EQUIV_TTL)
    _assert_isomorphic(original, exported)


# --- 3. Object properties with characteristics + domain/range -----------------

OBJ_PROP_TTL = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:Person a owl:Class .
ex:Address a owl:Class .

ex:hasAddress a owl:ObjectProperty, owl:FunctionalProperty ;
    rdfs:domain ex:Person ;
    rdfs:range ex:Address ;
    rdfs:label "has address"@en .

ex:knows a owl:ObjectProperty, owl:SymmetricProperty ;
    rdfs:domain ex:Person ;
    rdfs:range ex:Person .
"""


@pytest.mark.asyncio
async def test_object_properties_roundtrip(falkor_client: FalkorClient) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-objprops", OBJ_PROP_TTL)
    _assert_isomorphic(original, exported)


# --- 4. Datatype properties ---------------------------------------------------

DATA_PROP_TTL = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <https://example.com/ns/> .

ex:Person a owl:Class .

ex:name a owl:DatatypeProperty, owl:FunctionalProperty ;
    rdfs:domain ex:Person ;
    rdfs:range xsd:string .

ex:age a owl:DatatypeProperty ;
    rdfs:domain ex:Person ;
    rdfs:range xsd:integer .
"""


@pytest.mark.asyncio
async def test_datatype_properties_roundtrip(falkor_client: FalkorClient) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-dataprops", DATA_PROP_TTL)
    _assert_isomorphic(original, exported)


# --- 5. owl:inverseOf --------------------------------------------------------

INVERSE_TTL = """
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:hasParent a owl:ObjectProperty ;
    owl:inverseOf ex:hasChild .
ex:hasChild a owl:ObjectProperty .
"""


@pytest.mark.asyncio
async def test_inverse_of_roundtrip(falkor_client: FalkorClient) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-inverse", INVERSE_TTL)
    _assert_isomorphic(original, exported)


# --- 6. Restriction (someValuesFrom) + minCardinality ------------------------

RESTR_TTL = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <https://example.com/ns/> .

ex:Address a owl:Class .

ex:hasAddress a owl:ObjectProperty .
ex:hasName a owl:DatatypeProperty .

ex:Person a owl:Class ;
    rdfs:subClassOf [
        a owl:Restriction ;
        owl:onProperty ex:hasAddress ;
        owl:someValuesFrom ex:Address
    ] ;
    rdfs:subClassOf [
        a owl:Restriction ;
        owl:onProperty ex:hasName ;
        owl:minCardinality 1
    ] .
"""


@pytest.mark.asyncio
async def test_restrictions_roundtrip(falkor_client: FalkorClient) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-restrict", RESTR_TTL)
    _assert_isomorphic(original, exported)


# --- 7. SKOS concepts + broader + related + prefLabel + altLabel --------------

SKOS_TTL = """
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix ex: <https://example.com/ns/> .

ex:Vehicle a skos:Concept ;
    skos:prefLabel "Vehicle"@en ;
    skos:altLabel "Transport"@en ;
    skos:definition "A means of transport." .

ex:Car a skos:Concept ;
    skos:prefLabel "Car"@en ;
    skos:broader ex:Vehicle .

ex:Truck a skos:Concept ;
    skos:prefLabel "Truck"@en ;
    skos:broader ex:Vehicle ;
    skos:related ex:Car .
"""


@pytest.mark.asyncio
async def test_skos_concepts_roundtrip(falkor_client: FalkorClient) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-skos", SKOS_TTL)
    _assert_isomorphic(original, exported)


# --- 8. Individuals with datatype-property values + object-property assertions

INDIV_TTL = """
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <https://example.com/ns/> .

ex:Person a owl:Class .
ex:name a owl:DatatypeProperty .
ex:age a owl:DatatypeProperty .
ex:joinedOn a owl:DatatypeProperty .
ex:knows a owl:ObjectProperty .

ex:alice a ex:Person ;
    rdfs:label "Alice"@en ;
    ex:name "Alice" ;
    ex:age 30 ;
    ex:joinedOn "2024-01-15"^^xsd:date ;
    ex:knows ex:bob .

ex:bob a ex:Person ;
    rdfs:label "Bob"@en ;
    ex:name "Bob" .
"""


@pytest.mark.asyncio
async def test_individuals_with_literals_and_relations_roundtrip(
    falkor_client: FalkorClient,
) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-indiv", INDIV_TTL)
    _assert_isomorphic(original, exported)


# --- 9. Multilingual labels preserve all language tags ------------------------

MULTILING_TTL = """
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:Person a owl:Class ;
    rdfs:label "Person"@en ;
    rdfs:label "Personne"@fr ;
    rdfs:label "Persona"@es .
"""


@pytest.mark.asyncio
async def test_multilingual_labels_roundtrip(falkor_client: FalkorClient) -> None:
    original, exported = await _roundtrip(falkor_client, "onto:rt-multi", MULTILING_TTL)
    _assert_isomorphic(original, exported)


# --- 10. Real-world spoke fixture (example-spoke.ttl) -------------------------
# Exercises the whole suite together on a representative domain ontology.
# This is the file users actually import via the API; it must round-trip.


@pytest.mark.asyncio
async def test_example_spoke_fixture_roundtrip(falkor_client: FalkorClient) -> None:
    from pathlib import Path

    ttl_path = (
        Path(__file__).resolve().parents[3]
        / "ontologies"
        / "example-spoke.ttl"
    )
    ttl = ttl_path.read_text()
    # owl:Ontology triples (versionInfo, label on the ontology itself) aren't
    # stored in the LPG — filter to just the domain triples the mapping covers.
    original, exported = await _roundtrip(falkor_client, "onto:rt-spoke", ttl)
    _assert_covered_isomorphic(original, exported)


def _assert_covered_isomorphic(original: Graph, exported: Graph) -> None:
    """Like _assert_isomorphic but ignores triples on owl:Ontology subjects
    (metadata the LPG mapping deliberately doesn't round-trip yet)."""
    from rdflib import RDF, OWL

    def filtered(g: Graph) -> Graph:
        out = Graph()
        ontology_subjects = {s for s in g.subjects(RDF.type, OWL.Ontology)}
        for s, p, o in g:
            if s in ontology_subjects:
                continue
            out.add((s, p, o))
        return out

    _assert_isomorphic(filtered(original), filtered(exported))
