"""Deterministic blank-node IRI minting (RDF_LPG_MAPPING.md §16).

Goal: the same RDF document re-imported yields identical `urn:bn:<uuid>` IRIs
for every blank node, so ontology edits don't fragment identity over time.
"""

from __future__ import annotations

import uuid
from typing import Iterable

from rdflib import BNode, Graph
from rdflib.term import Identifier

# Namespace UUID used for uuid5. Arbitrary but stable.
_BNODE_NS = uuid.UUID("6bae7d2e-8a5e-4a45-9c1a-13e8a2f3c8ad")


def _canonical_block(graph: Graph, bnode: BNode) -> str:
    """Produce a stable N-Triples serialization of all triples touching `bnode`.

    Other blank nodes in the block are replaced by `_:X` so nested bnode names
    don't leak into the canonical form.
    """
    triples: list[tuple[Identifier, Identifier, Identifier]] = []
    for s, p, o in graph.triples((bnode, None, None)):
        triples.append((s, p, o))
    for s, p, o in graph.triples((None, None, bnode)):
        triples.append((s, p, o))

    def render(term: Identifier) -> str:
        if isinstance(term, BNode):
            return "_:X" if term == bnode else "_:Y"
        return term.n3()

    lines = sorted(
        f"{render(s)} {render(p)} {render(o)} ." for s, p, o in triples
    )
    return "\n".join(lines)


def bnode_iri(graph_iri: str, graph: Graph, bnode: BNode) -> str:
    """Mint the deterministic URN for this blank node in this ontology graph."""
    block = _canonical_block(graph, bnode)
    ns_uuid = uuid.uuid5(_BNODE_NS, graph_iri)
    bn_uuid = uuid.uuid5(ns_uuid, block)
    return f"urn:bn:{bn_uuid}"


def iri_for_term(graph_iri: str, graph: Graph, term: Identifier) -> str:
    """Return the full IRI for any RDF term (IRI pass-through; bnode → URN)."""
    if isinstance(term, BNode):
        return bnode_iri(graph_iri, graph, term)
    return str(term)


def collect_bnode_map(graph_iri: str, graph: Graph) -> dict[BNode, str]:
    """Precompute a `{bnode: urn}` map for every blank node in the graph."""
    result: dict[BNode, str] = {}
    for subj in graph.subjects():
        if isinstance(subj, BNode) and subj not in result:
            result[subj] = bnode_iri(graph_iri, graph, subj)
    for obj in graph.objects():
        if isinstance(obj, BNode) and obj not in result:
            result[obj] = bnode_iri(graph_iri, graph, obj)
    return result


__all__ = ["bnode_iri", "iri_for_term", "collect_bnode_map"]
