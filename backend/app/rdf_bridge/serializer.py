"""LPG → RDF serializer.

Reads a FalkorDB named graph and reconstructs an rdflib Graph that is
isomorphic to the original for every construct in RDF_LPG_MAPPING.md.

The round-trip test suite is the gate on correctness.
"""

from __future__ import annotations

import json
from typing import Any

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from app.falkor.client import FalkorClient


class LPGToRDFSerializer:
    def __init__(self, falkor: FalkorClient) -> None:
        self._falkor = falkor

    async def serialize(self, graph_key: str) -> Graph:
        g = Graph()

        await self._classes(g, graph_key)
        await self._restrictions(g, graph_key)
        await self._subclass_edges(g, graph_key)
        await self._equivalent_disjoint(g, graph_key)
        await self._object_properties(g, graph_key)
        await self._datatype_properties(g, graph_key)
        await self._inverse_of(g, graph_key)
        await self._concepts(g, graph_key)
        await self._broader_related(g, graph_key)
        await self._individuals(g, graph_key)

        return g

    # ---- classes ---------------------------------------------------------

    async def _classes(self, g: Graph, graph_key: str) -> None:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (c:Class) RETURN c.iri AS iri, c.label AS label, c.labelsJson AS labels, "
            "c.commentsJson AS comments, c.definitionsJson AS definitions, "
            "c.prefLabelsJson AS prefLabels, c.altLabelsJson AS altLabels, "
            "c.deprecated AS deprecated",
        )
        for r in rows:
            subj = URIRef(r["iri"])
            g.add((subj, RDF.type, OWL.Class))
            self._emit_labels(g, subj, r.get("labels"), r.get("label"))
            _emit_records(g, subj, RDFS.comment, r.get("comments"))
            _emit_records(g, subj, SKOS.definition, r.get("definitions"))
            _emit_records(g, subj, SKOS.prefLabel, r.get("prefLabels"))
            _emit_records(g, subj, SKOS.altLabel, r.get("altLabels"))
            if r.get("deprecated"):
                g.add((subj, OWL.deprecated, Literal(True)))

    # ---- restrictions ----------------------------------------------------

    async def _restrictions(self, g: Graph, graph_key: str) -> None:
        self._restriction_bnodes: dict[str, BNode] = {}
        rows = await self._falkor.query(
            graph_key,
            "MATCH (r:Restriction) RETURN r.iri AS iri, r.kind AS kind, "
            "r.onProperty AS onProperty, r.filler AS filler, r.min AS min, "
            "r.max AS max, r.hasValue AS hasValue",
        )
        for r in rows:
            bn = BNode()
            self._restriction_bnodes[r["iri"]] = bn
            g.add((bn, RDF.type, OWL.Restriction))
            if r.get("onProperty"):
                g.add((bn, OWL.onProperty, URIRef(r["onProperty"])))
            kind = r.get("kind")
            filler = r.get("filler")
            min_v = r.get("min")
            max_v = r.get("max")
            if kind == "someValuesFrom" and filler:
                g.add((bn, OWL.someValuesFrom, URIRef(filler)))
            elif kind == "allValuesFrom" and filler:
                g.add((bn, OWL.allValuesFrom, URIRef(filler)))
            elif kind == "hasValue" and r.get("hasValue"):
                g.add((bn, OWL.hasValue, Literal(r["hasValue"])))
            elif kind == "minCardinality" and min_v is not None:
                g.add((bn, OWL.minCardinality, Literal(int(min_v))))
            elif kind == "maxCardinality" and max_v is not None:
                g.add((bn, OWL.maxCardinality, Literal(int(max_v))))
            elif kind == "exactCardinality" and min_v is not None:
                g.add((bn, OWL.cardinality, Literal(int(min_v))))

    # ---- subClassOf ------------------------------------------------------

    async def _subclass_edges(self, g: Graph, graph_key: str) -> None:
        # Class → Class
        rows = await self._falkor.query(
            graph_key,
            "MATCH (c:Class)-[r:SUBCLASS_OF]->(p:Class) "
            "WHERE coalesce(r.inferred, false) = false "
            "RETURN c.iri AS child, p.iri AS parent",
        )
        for row in rows:
            g.add((URIRef(row["child"]), RDFS.subClassOf, URIRef(row["parent"])))
        # Class → Restriction
        rows = await self._falkor.query(
            graph_key,
            "MATCH (c:Class)-[r:SUBCLASS_OF]->(p:Restriction) "
            "WHERE coalesce(r.inferred, false) = false "
            "RETURN c.iri AS child, p.iri AS restriction",
        )
        for row in rows:
            bn = self._restriction_bnodes.get(row["restriction"])
            if bn is not None:
                g.add((URIRef(row["child"]), RDFS.subClassOf, bn))

    # ---- equivalent / disjoint ------------------------------------------

    async def _equivalent_disjoint(self, g: Graph, graph_key: str) -> None:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (a:Class)-[:EQUIVALENT_CLASS]->(b:Class) "
            "RETURN a.iri AS a, b.iri AS b",
        )
        for row in rows:
            g.add((URIRef(row["a"]), OWL.equivalentClass, URIRef(row["b"])))
        rows = await self._falkor.query(
            graph_key,
            "MATCH (a:Class)-[:DISJOINT_WITH]->(b:Class) "
            "RETURN a.iri AS a, b.iri AS b",
        )
        for row in rows:
            g.add((URIRef(row["a"]), OWL.disjointWith, URIRef(row["b"])))

    # ---- object properties ----------------------------------------------

    async def _object_properties(self, g: Graph, graph_key: str) -> None:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (p:ObjectProperty) RETURN p.iri AS iri, p.label AS label, "
            "p.labelsJson AS labels, p.commentsJson AS comments, p.definitionsJson AS definitions, "
            "p.prefLabelsJson AS prefLabels, p.altLabelsJson AS altLabels, "
            "p.domain AS domain, p.range AS range, p.functional AS functional, "
            "p.inverseFunctional AS inverseFunctional, p.symmetric AS symmetric, "
            "p.asymmetric AS asymmetric, p.transitive AS transitive, "
            "p.reflexive AS reflexive, p.irreflexive AS irreflexive",
        )
        for r in rows:
            subj = URIRef(r["iri"])
            g.add((subj, RDF.type, OWL.ObjectProperty))
            self._emit_labels(g, subj, r.get("labels"), r.get("label"))
            _emit_records(g, subj, RDFS.comment, r.get("comments"))
            _emit_records(g, subj, SKOS.definition, r.get("definitions"))
            _emit_records(g, subj, SKOS.prefLabel, r.get("prefLabels"))
            _emit_records(g, subj, SKOS.altLabel, r.get("altLabels"))
            for d in r.get("domain") or []:
                g.add((subj, RDFS.domain, URIRef(d)))
            for rng in r.get("range") or []:
                g.add((subj, RDFS.range, URIRef(rng)))
            for flag, type_iri in (
                ("functional", OWL.FunctionalProperty),
                ("inverseFunctional", OWL.InverseFunctionalProperty),
                ("symmetric", OWL.SymmetricProperty),
                ("asymmetric", OWL.AsymmetricProperty),
                ("transitive", OWL.TransitiveProperty),
                ("reflexive", OWL.ReflexiveProperty),
                ("irreflexive", OWL.IrreflexiveProperty),
            ):
                if r.get(flag):
                    g.add((subj, RDF.type, type_iri))

    async def _datatype_properties(self, g: Graph, graph_key: str) -> None:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (p:DatatypeProperty) RETURN p.iri AS iri, p.label AS label, "
            "p.labelsJson AS labels, p.commentsJson AS comments, p.definitionsJson AS definitions, "
            "p.prefLabelsJson AS prefLabels, p.altLabelsJson AS altLabels, "
            "p.domain AS domain, p.range AS range, p.functional AS functional",
        )
        for r in rows:
            subj = URIRef(r["iri"])
            g.add((subj, RDF.type, OWL.DatatypeProperty))
            self._emit_labels(g, subj, r.get("labels"), r.get("label"))
            _emit_records(g, subj, RDFS.comment, r.get("comments"))
            _emit_records(g, subj, SKOS.definition, r.get("definitions"))
            _emit_records(g, subj, SKOS.prefLabel, r.get("prefLabels"))
            _emit_records(g, subj, SKOS.altLabel, r.get("altLabels"))
            for d in r.get("domain") or []:
                g.add((subj, RDFS.domain, URIRef(d)))
            for rng in r.get("range") or []:
                g.add((subj, RDFS.range, URIRef(rng)))
            if r.get("functional"):
                g.add((subj, RDF.type, OWL.FunctionalProperty))

    async def _inverse_of(self, g: Graph, graph_key: str) -> None:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (a:ObjectProperty)-[:INVERSE_OF]->(b:ObjectProperty) "
            "RETURN a.iri AS a, b.iri AS b",
        )
        for r in rows:
            g.add((URIRef(r["a"]), OWL.inverseOf, URIRef(r["b"])))

    # ---- SKOS ------------------------------------------------------------

    async def _concepts(self, g: Graph, graph_key: str) -> None:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (c:Concept) RETURN c.iri AS iri, c.prefLabelsJson AS prefLabels, "
            "c.altLabelsJson AS altLabels, c.definition AS definition, c.notation AS notation, "
            "c.scopeNote AS scopeNote, c.example AS example, c.inScheme AS inScheme",
        )
        for r in rows:
            subj = URIRef(r["iri"])
            g.add((subj, RDF.type, SKOS.Concept))
            for rec in _as_records(r.get("prefLabels")):
                g.add((subj, SKOS.prefLabel, _literal_from(rec)))
            for rec in _as_records(r.get("altLabels")):
                g.add((subj, SKOS.altLabel, _literal_from(rec)))
            if r.get("definition"):
                g.add((subj, SKOS.definition, Literal(r["definition"])))
            if r.get("notation"):
                g.add((subj, SKOS.notation, Literal(r["notation"])))
            if r.get("scopeNote"):
                g.add((subj, SKOS.scopeNote, Literal(r["scopeNote"])))
            if r.get("example"):
                g.add((subj, SKOS.example, Literal(r["example"])))
            if r.get("inScheme"):
                g.add((subj, SKOS.inScheme, URIRef(r["inScheme"])))

    async def _broader_related(self, g: Graph, graph_key: str) -> None:
        rows = await self._falkor.query(
            graph_key,
            "MATCH (a:Concept)-[:BROADER]->(b:Concept) RETURN a.iri AS a, b.iri AS b",
        )
        for r in rows:
            g.add((URIRef(r["a"]), SKOS.broader, URIRef(r["b"])))
        rows = await self._falkor.query(
            graph_key,
            "MATCH (a:Concept)-[:RELATED]->(b:Concept) RETURN a.iri AS a, b.iri AS b",
        )
        for r in rows:
            g.add((URIRef(r["a"]), SKOS.related, URIRef(r["b"])))

    # ---- individuals -----------------------------------------------------

    async def _individuals(self, g: Graph, graph_key: str) -> None:
        inds = await self._falkor.query(
            graph_key,
            "MATCH (i:Individual) RETURN i.iri AS iri, i.label AS label, "
            "i.labelsJson AS labels, i.classes AS classes, i.literalsJson AS literals",
        )
        for r in inds:
            subj = URIRef(r["iri"])
            for klass in r.get("classes") or []:
                g.add((subj, RDF.type, URIRef(klass)))
            self._emit_labels(g, subj, r.get("labels"), r.get("label"))
            for rec in _as_records(r.get("literals")):
                prop = rec.get("property")
                if not prop:
                    continue
                g.add((subj, URIRef(prop), _literal_from(rec)))

        # Object property assertions
        edges = await self._falkor.query(
            graph_key,
            "MATCH (a:Individual)-[r:REL]->(b:Individual) "
            "RETURN a.iri AS a, b.iri AS b, r.property AS property",
        )
        for e in edges:
            if e.get("property"):
                g.add((URIRef(e["a"]), URIRef(e["property"]), URIRef(e["b"])))

    # ---- helpers ---------------------------------------------------------

    @staticmethod
    def _emit_labels(
        g: Graph, subj: URIRef, labels_raw: Any, scalar: str | None
    ) -> None:
        labels = _as_records(labels_raw)
        if labels:
            for rec in labels:
                g.add((subj, RDFS.label, _literal_from(rec)))
        elif scalar:
            g.add((subj, RDFS.label, Literal(scalar)))


def _as_records(val: Any) -> list[dict[str, Any]]:
    """Decode a JSON-encoded records string (new storage) or pass through a list (legacy)."""
    if not val:
        return []
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [v for v in parsed if isinstance(v, dict)]
        return []
    if isinstance(val, list):
        return [v for v in val if isinstance(v, dict)]
    return []


def _emit_records(g: Graph, subj: URIRef, predicate: URIRef, records_raw: Any) -> None:
    for rec in _as_records(records_raw):
        g.add((subj, predicate, _literal_from(rec)))


def _literal_from(rec: dict[str, Any]) -> Literal:
    value = rec.get("value", "")
    lang = rec.get("lang")
    datatype = rec.get("datatype")
    if lang:
        return Literal(value, lang=lang)
    if datatype:
        return Literal(value, datatype=URIRef(datatype))
    return Literal(value)
