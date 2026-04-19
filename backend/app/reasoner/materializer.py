"""OWL-RL materialization.

Reconstructs the data graph from FalkorDB (asserted triples only, inferred
edges are filtered out by the serializer), expands it with owlrl, diffs new
triples and writes the ones we map back into FalkorDB with `inferred: true`.

MVP scope — we only round-trip the entailments that map cleanly to LPG edges:

  * `rdfs:subClassOf` transitive closure → additional `SUBCLASS_OF` edges
  * `rdf:type` via subclass hierarchy → additional `INSTANCE_OF` edges
  * `owl:inverseOf` across `Individual` pairs → additional `REL` edges

Everything else (owl:Thing typing, rdfs:Resource typing, domain/range
promotion to untyped IRIs) is deliberately ignored — we don't mint new
nodes, we only thicken existing LPG edges.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from owlrl import DeductiveClosure, RDFS_OWLRL_Semantics  # type: ignore[import-untyped]
from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS

from app.core.logging import get_logger
from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService

log = get_logger(__name__)


@dataclass
class MaterializationReport:
    slug: str
    asserted_triples: int
    entailed_triples: int
    wrote_subclass_edges: int
    wrote_instance_edges: int
    wrote_rel_edges: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "assertedTriples": self.asserted_triples,
            "entailedTriples": self.entailed_triples,
            "wroteSubclassEdges": self.wrote_subclass_edges,
            "wroteInstanceEdges": self.wrote_instance_edges,
            "wroteRelEdges": self.wrote_rel_edges,
        }


_IGNORED_TYPES = {
    OWL.Class,
    OWL.ObjectProperty,
    OWL.DatatypeProperty,
    OWL.NamedIndividual,
    OWL.Thing,
    OWL.Nothing,
    RDFS.Class,
    RDFS.Resource,
    RDF.Property,
}


class Materializer:
    def __init__(self, falkor: FalkorClient, ontology: OntologyService) -> None:
        self._falkor = falkor
        self._ontology = ontology
        self._prov: Any = None

    def set_prov(self, prov: Any) -> None:
        self._prov = prov

    async def materialize(self, slug: str) -> MaterializationReport:
        ont = await self._ontology.get_by_slug(slug)
        graph_key = ont.graph_key()

        # 1. wipe previous inferred edges so the closure is authoritative.
        await self._clear_inferred(graph_key)

        # 2. rebuild asserted graph.
        asserted = await self._ontology._serializer.serialize(graph_key)
        asserted_len = len(asserted)

        # 3. closure on a copy; RDFS+OWL-RL semantics, no axiomatic triples.
        closed = Graph()
        for t in asserted:
            closed.add(t)
        DeductiveClosure(
            RDFS_OWLRL_Semantics,
            rdfs_closure=True,
            axiomatic_triples=False,
            datatype_axioms=False,
        ).expand(closed)

        # 4. write the entailments we care about.
        entailed = closed - asserted

        subj_class_iris = await self._class_iris(graph_key)
        ind_iris = await self._individual_iris(graph_key)

        sub_edges = 0
        inst_edges = 0
        rel_edges = 0

        for s, p, o in entailed:
            if not isinstance(s, URIRef) or not isinstance(o, URIRef):
                continue
            if s == o:
                continue  # skip reflexive noise
            if p == RDFS.subClassOf:
                if str(s) in subj_class_iris and str(o) in subj_class_iris:
                    sub_edges += await self._write_subclass(graph_key, str(s), str(o))
            elif p == RDF.type:
                if o in _IGNORED_TYPES:
                    continue
                if str(s) in ind_iris and str(o) in subj_class_iris:
                    inst_edges += await self._write_instance(
                        graph_key, str(s), str(o)
                    )
            else:
                if (
                    str(s) in ind_iris
                    and str(o) in ind_iris
                    and await self._is_object_property(graph_key, str(p))
                ):
                    rel_edges += await self._write_rel(
                        graph_key, str(s), str(o), str(p)
                    )

        log.info(
            "materialized",
            slug=slug,
            asserted=asserted_len,
            entailed=len(entailed),
            sub=sub_edges,
            inst=inst_edges,
            rel=rel_edges,
        )
        report = MaterializationReport(
            slug=slug,
            asserted_triples=asserted_len,
            entailed_triples=len(entailed),
            wrote_subclass_edges=sub_edges,
            wrote_instance_edges=inst_edges,
            wrote_rel_edges=rel_edges,
        )
        if self._prov is not None:
            try:
                await self._prov.record(
                    type="reasoner.materialize",
                    target_slug=slug,
                    payload=report.to_dict(),
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("prov.record_failed", type="reasoner.materialize", err=str(exc))
        return report

    # ---- helpers ---------------------------------------------------------

    async def _clear_inferred(self, graph_key: str) -> None:
        await self._falkor.query(
            graph_key,
            "MATCH ()-[r]->() WHERE r.inferred = true DELETE r",
        )

    async def _class_iris(self, graph_key: str) -> set[str]:
        rows = await self._falkor.query(
            graph_key, "MATCH (c:Class) RETURN c.iri AS iri"
        )
        return {r["iri"] for r in rows if r.get("iri")}

    async def _individual_iris(self, graph_key: str) -> set[str]:
        rows = await self._falkor.query(
            graph_key, "MATCH (i:Individual) RETURN i.iri AS iri"
        )
        return {r["iri"] for r in rows if r.get("iri")}

    async def _is_object_property(self, graph_key: str, iri: str) -> bool:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (p:ObjectProperty {iri: $iri}) RETURN p.iri AS iri LIMIT 1",
            {"iri": iri},
        )
        return bool(rows)

    async def _write_subclass(
        self, graph_key: str, child: str, parent: str
    ) -> int:
        # MERGE with ON CREATE inferred=true; leave asserted edges alone.
        before = await self._falkor.query(
            graph_key,
            "MATCH (c:Class {iri: $child})-[r:SUBCLASS_OF]->(p:Class {iri: $parent}) "
            "RETURN count(r) AS n",
            {"child": child, "parent": parent},
        )
        if before and before[0].get("n", 0) > 0:
            return 0
        await self._falkor.query(
            graph_key,
            "MATCH (c:Class {iri: $child}), (p:Class {iri: $parent}) "
            "CREATE (c)-[r:SUBCLASS_OF {inferred: true}]->(p)",
            {"child": child, "parent": parent},
        )
        return 1

    async def _write_instance(
        self, graph_key: str, individual: str, klass: str
    ) -> int:
        before = await self._falkor.query(
            graph_key,
            "MATCH (i:Individual {iri: $ind})-[r:INSTANCE_OF]->(c:Class {iri: $cls}) "
            "RETURN count(r) AS n",
            {"ind": individual, "cls": klass},
        )
        if before and before[0].get("n", 0) > 0:
            return 0
        await self._falkor.query(
            graph_key,
            "MATCH (i:Individual {iri: $ind}), (c:Class {iri: $cls}) "
            "CREATE (i)-[r:INSTANCE_OF {inferred: true}]->(c)",
            {"ind": individual, "cls": klass},
        )
        return 1

    async def _write_rel(
        self, graph_key: str, subj: str, obj: str, property_iri: str
    ) -> int:
        before = await self._falkor.query(
            graph_key,
            "MATCH (a:Individual {iri: $a})-[r:REL {property: $p}]->(b:Individual {iri: $b}) "
            "RETURN count(r) AS n",
            {"a": subj, "b": obj, "p": property_iri},
        )
        if before and before[0].get("n", 0) > 0:
            return 0
        await self._falkor.query(
            graph_key,
            "MATCH (a:Individual {iri: $a}), (b:Individual {iri: $b}) "
            "CREATE (a)-[r:REL {property: $p, inferred: true}]->(b)",
            {"a": subj, "b": obj, "p": property_iri},
        )
        return 1
