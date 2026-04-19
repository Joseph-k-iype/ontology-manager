"""Unit tests for _extract_restriction — the pure function that turns a
restriction BNode into the `(kind, onProperty, filler, min, max, hasValue)`
tuple used by the mapper.

No FalkorDB required.
"""

from __future__ import annotations

from rdflib import BNode, Graph

from app.rdf_bridge.mapper import _extract_restriction

SOME_VALUES = """
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:Person a owl:Class ;
    <http://www.w3.org/2000/01/rdf-schema#subClassOf> [
        a owl:Restriction ;
        owl:onProperty ex:hasAddress ;
        owl:someValuesFrom ex:Address
    ] .
"""

MIN_CARD = """
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:Person <http://www.w3.org/2000/01/rdf-schema#subClassOf> [
    a owl:Restriction ;
    owl:onProperty ex:hasName ;
    owl:minCardinality 1
] .
"""

HAS_VALUE = """
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix ex: <https://example.com/ns/> .

ex:RedThing <http://www.w3.org/2000/01/rdf-schema#subClassOf> [
    a owl:Restriction ;
    owl:onProperty ex:hasColor ;
    owl:hasValue "red"
] .
"""


def _parse(data: str) -> Graph:
    g = Graph()
    g.parse(data=data, format="turtle")
    return g


def _first_restriction(g: Graph) -> BNode:
    from rdflib.namespace import OWL, RDF
    for s in g.subjects(RDF.type, OWL.Restriction):
        assert isinstance(s, BNode)
        return s
    raise AssertionError("no restriction bnode found")


def test_extract_some_values_from() -> None:
    g = _parse(SOME_VALUES)
    bn = _first_restriction(g)
    kind, on_prop, filler, min_v, max_v, has_value = _extract_restriction(g, bn)
    assert kind == "someValuesFrom"
    assert on_prop == "https://example.com/ns/hasAddress"
    assert filler == "https://example.com/ns/Address"
    assert min_v is None and max_v is None and has_value is None


def test_extract_min_cardinality() -> None:
    g = _parse(MIN_CARD)
    bn = _first_restriction(g)
    kind, on_prop, filler, min_v, max_v, has_value = _extract_restriction(g, bn)
    assert kind == "minCardinality"
    assert on_prop == "https://example.com/ns/hasName"
    assert min_v == 1
    assert filler is None and max_v is None and has_value is None


def test_extract_has_value() -> None:
    g = _parse(HAS_VALUE)
    bn = _first_restriction(g)
    kind, on_prop, filler, min_v, max_v, has_value = _extract_restriction(g, bn)
    assert kind == "hasValue"
    assert on_prop == "https://example.com/ns/hasColor"
    assert has_value == "red"
