"""Deterministic blank-node IRI minting (RDF_LPG_MAPPING.md §16)."""

from __future__ import annotations

import pytest
from rdflib import Graph

from app.rdf_bridge.blank_nodes import bnode_iri, collect_bnode_map

TTL_WITH_BNODE = """
@prefix ex: <https://example.com/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

ex:Person a owl:Class .
ex:Person rdfs:subClassOf [
    a owl:Restriction ;
    owl:onProperty ex:hasName ;
    owl:minCardinality 1
] .
"""


def _parse(data: str) -> Graph:
    g = Graph()
    g.parse(data=data, format="turtle")
    return g


def test_bnode_iri_is_determinstic_across_reparse() -> None:
    g1 = _parse(TTL_WITH_BNODE)
    g2 = _parse(TTL_WITH_BNODE)

    bmap1 = collect_bnode_map("onto:test", g1)
    bmap2 = collect_bnode_map("onto:test", g2)

    assert len(bmap1) == 1 and len(bmap2) == 1
    # Same canonical block → same URN, even though rdflib picks different BNode() names.
    iri1 = next(iter(bmap1.values()))
    iri2 = next(iter(bmap2.values()))
    assert iri1 == iri2
    assert iri1.startswith("urn:bn:")


def test_bnode_iri_differs_per_graph_iri() -> None:
    g = _parse(TTL_WITH_BNODE)
    bnode = next(iter(collect_bnode_map("onto:one", g).keys()))
    iri_one = bnode_iri("onto:one", g, bnode)
    iri_two = bnode_iri("onto:two", g, bnode)
    assert iri_one != iri_two
