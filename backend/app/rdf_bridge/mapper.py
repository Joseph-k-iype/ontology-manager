"""RDF → FalkorDB LPG mapper.

Implements shared/RDF_LPG_MAPPING.md. The round-trip test suite under
backend/tests/integration/test_rdf_bridge_roundtrip.py is the gate.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS
from rdflib.term import BNode, Identifier

from app.core.logging import get_logger
from app.falkor.client import FalkorClient
from app.falkor.cypher_builder import (
    merge_broader,
    merge_class,
    merge_concept,
    merge_datatype_property,
    merge_disjoint_with,
    merge_domain_edge,
    merge_equivalent_class,
    merge_individual,
    merge_instance_of,
    merge_inverse_of,
    merge_object_property,
    merge_range_edge,
    merge_rel_between_individuals,
    merge_related,
    merge_restriction,
    merge_subclass_of,
    merge_subclass_of_restriction,
    sanitize_label,
    set_literals_on_individual,
)
from app.rdf_bridge.blank_nodes import collect_bnode_map, iri_for_term

log = get_logger(__name__)


@dataclass
class ImportStats:
    graph: str
    classes: int = 0
    object_properties: int = 0
    datatype_properties: int = 0
    individuals: int = 0
    concepts: int = 0
    restrictions: int = 0
    subclass_edges: int = 0
    instance_of_edges: int = 0
    equivalent_class_edges: int = 0
    disjoint_with_edges: int = 0
    inverse_of_edges: int = 0
    broader_edges: int = 0
    related_edges: int = 0
    rel_edges: int = 0
    literal_entries: int = 0
    skipped: list[str] = field(default_factory=list)


# ---------- literal helpers ----------


def _lit_record(lit: Literal) -> dict[str, Any]:
    """Uniform {value, datatype, lang} record for any rdflib Literal."""
    return {
        "value": str(lit),
        "datatype": str(lit.datatype) if lit.datatype else None,
        "lang": str(lit.language) if lit.language else None,
    }


def _encode(records: list[dict[str, Any]]) -> str:
    """JSON-encode a list of records for storage as a FalkorDB string property."""
    return json.dumps(records, ensure_ascii=False, separators=(",", ":"))


def _labels_for(graph: Graph, subj: Identifier) -> tuple[str | None, list[dict[str, Any]]]:
    """Return (scalar_en_or_first, full_labels_array) for rdfs:label on `subj`."""
    labels: list[dict[str, Any]] = []
    en_scalar: str | None = None
    first_scalar: str | None = None
    for lbl in graph.objects(subj, RDFS.label):
        if not isinstance(lbl, Literal):
            continue
        rec = _lit_record(lbl)
        labels.append(rec)
        if first_scalar is None:
            first_scalar = str(lbl)
        if (lbl.language or "").startswith("en"):
            en_scalar = str(lbl)
    return (en_scalar or first_scalar), labels


def _records_for(
    graph: Graph, subj: Identifier, predicate: URIRef
) -> list[dict[str, Any]]:
    """Collect all Literal objects for `predicate` on `subj` as lang-aware records."""
    out: list[dict[str, Any]] = []
    for obj in graph.objects(subj, predicate):
        if isinstance(obj, Literal):
            out.append(_lit_record(obj))
    return out


def _skos_labels_for(
    graph: Graph, subj: Identifier, predicate: URIRef
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for val in graph.objects(subj, predicate):
        if isinstance(val, Literal):
            out.append(_lit_record(val))
    return out


def _skos_scalar(graph: Graph, subj: Identifier, predicate: URIRef) -> str | None:
    for val in graph.objects(subj, predicate):
        if isinstance(val, Literal):
            return str(val)
    return None


def _flag(graph: Graph, subj: Identifier, type_iri: URIRef) -> bool:
    return (subj, RDF.type, type_iri) in graph


def _local_name(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[-1]
    return iri.rsplit("/", 1)[-1] or iri


def _namespace_of(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[0] + "#"
    return iri.rsplit("/", 1)[0] + "/"


# Restriction kind → (predicate, extractor hint)
_RESTR_PREDS: dict[str, URIRef] = {
    "someValuesFrom": OWL.someValuesFrom,
    "allValuesFrom": OWL.allValuesFrom,
    "hasValue": OWL.hasValue,
    "minCardinality": OWL.minCardinality,
    "maxCardinality": OWL.maxCardinality,
    "exactCardinality": OWL.cardinality,
    "minQualifiedCardinality": OWL.minQualifiedCardinality,
    "maxQualifiedCardinality": OWL.maxQualifiedCardinality,
    "exactQualifiedCardinality": OWL.qualifiedCardinality,
}


# ---------- main importer ----------


class RDFToLPGMapper:
    """Imports an rdflib Graph into a FalkorDB named graph per the mapping spec."""

    def __init__(self, falkor: FalkorClient) -> None:
        self._falkor = falkor

    async def import_graph(self, graph_key: str, rdf: Graph, *, source: str) -> ImportStats:
        await self._ensure_indexes(graph_key)

        # Deterministic bnode → URN (RDF_LPG_MAPPING.md §16).
        bnode_map = collect_bnode_map(graph_key, rdf)

        def iri_of(term: Identifier) -> str:
            if isinstance(term, BNode):
                return bnode_map.get(term) or iri_for_term(graph_key, rdf, term)
            return str(term)

        stats = ImportStats(graph=graph_key)

        # Classification passes. We do these up-front so order doesn't matter
        # when we encounter subjects whose type is declared later in the file.
        class_iris: set[str] = {
            iri_of(s) for s in rdf.subjects(RDF.type, OWL.Class) if isinstance(s, (URIRef, BNode))
        }
        obj_prop_iris: set[str] = {
            str(s) for s in rdf.subjects(RDF.type, OWL.ObjectProperty) if isinstance(s, URIRef)
        }
        data_prop_iris: set[str] = {
            str(s) for s in rdf.subjects(RDF.type, OWL.DatatypeProperty) if isinstance(s, URIRef)
        }
        concept_iris: set[str] = {
            str(s) for s in rdf.subjects(RDF.type, SKOS.Concept) if isinstance(s, URIRef)
        }
        # Restrictions are anonymous :Class :Restriction axioms.
        restriction_nodes: set[BNode] = {
            s for s in rdf.subjects(RDF.type, OWL.Restriction) if isinstance(s, BNode)
        }

        # Individuals: anything typed to a non-meta URIRef that isn't otherwise
        # classified as a property or concept (those get their own labels).
        meta_types: set[URIRef] = {
            OWL.Ontology,
            OWL.Class,
            OWL.ObjectProperty,
            OWL.DatatypeProperty,
            OWL.AnnotationProperty,
            OWL.Restriction,
            OWL.FunctionalProperty,
            OWL.InverseFunctionalProperty,
            OWL.SymmetricProperty,
            OWL.AsymmetricProperty,
            OWL.TransitiveProperty,
            OWL.ReflexiveProperty,
            OWL.IrreflexiveProperty,
            RDFS.Class,
            RDFS.Datatype,
            RDF.Property,
            SKOS.ConceptScheme,
            SKOS.Concept,
        }

        # --- 1. Classes (§1) ----------------------------------------------------
        for subj in class_iris:
            await self._upsert_class(graph_key, rdf, subj)
            stats.classes += 1

        # --- 2. Restrictions (§7) ----------------------------------------------
        restriction_iris_by_bnode: dict[BNode, str] = {}
        for bnode in restriction_nodes:
            restr_iri = iri_of(bnode)
            restriction_iris_by_bnode[bnode] = restr_iri
            kind, on_prop, filler, min_v, max_v, has_value = _extract_restriction(rdf, bnode)
            await self._falkor.query(
                graph_key,
                merge_restriction(),
                {
                    "iri": restr_iri,
                    "kind": kind,
                    "onProperty": on_prop,
                    "filler": filler,
                    "min": min_v,
                    "max": max_v,
                    "hasValue": has_value,
                },
            )
            stats.restrictions += 1

        # --- 3. subClassOf edges (§2) + subClassOf-to-Restriction --------------
        for s, _, o in rdf.triples((None, RDFS.subClassOf, None)):
            if not isinstance(s, (URIRef, BNode)):
                continue
            child_iri = iri_of(s)
            await self._ensure_class(graph_key, child_iri, class_iris)

            if isinstance(o, BNode) and o in restriction_nodes:
                parent_iri = restriction_iris_by_bnode[o]
                await self._falkor.query(
                    graph_key,
                    merge_subclass_of_restriction(),
                    {"child": child_iri, "parent": parent_iri, "source": source},
                )
                stats.subclass_edges += 1
                continue

            if not isinstance(o, (URIRef, BNode)):
                continue
            parent_iri = iri_of(o)
            await self._ensure_class(graph_key, parent_iri, class_iris)
            await self._falkor.query(
                graph_key,
                merge_subclass_of(),
                {
                    "child": child_iri,
                    "parent": parent_iri,
                    "inferred": False,
                    "source": source,
                },
            )
            stats.subclass_edges += 1

        # --- 4. equivalentClass / disjointWith ---------------------------------
        for s, _, o in rdf.triples((None, OWL.equivalentClass, None)):
            if not isinstance(s, URIRef) or not isinstance(o, URIRef):
                continue
            await self._ensure_class(graph_key, str(s), class_iris)
            await self._ensure_class(graph_key, str(o), class_iris)
            await self._falkor.query(
                graph_key, merge_equivalent_class(),
                {"a": str(s), "b": str(o), "source": source},
            )
            stats.equivalent_class_edges += 1

        for s, _, o in rdf.triples((None, OWL.disjointWith, None)):
            if not isinstance(s, URIRef) or not isinstance(o, URIRef):
                continue
            await self._ensure_class(graph_key, str(s), class_iris)
            await self._ensure_class(graph_key, str(o), class_iris)
            await self._falkor.query(
                graph_key, merge_disjoint_with(),
                {"a": str(s), "b": str(o), "source": source},
            )
            stats.disjoint_with_edges += 1

        # --- 5. Object properties (§5) ------------------------------------------
        for prop_iri in obj_prop_iris:
            subj = URIRef(prop_iri)
            label, labels_arr = _labels_for(rdf, subj)
            domain_iris = [str(o) for o in rdf.objects(subj, RDFS.domain) if isinstance(o, URIRef)]
            range_iris = [str(o) for o in rdf.objects(subj, RDFS.range) if isinstance(o, URIRef)]
            params = {
                "iri": prop_iri,
                "label": label,
                "labelsJson": _encode(labels_arr),
                "commentsJson": _encode(_records_for(rdf, subj, RDFS.comment)),
                "definitionsJson": _encode(_records_for(rdf, subj, SKOS.definition)),
                "prefLabelsJson": _encode(_records_for(rdf, subj, SKOS.prefLabel)),
                "altLabelsJson": _encode(_records_for(rdf, subj, SKOS.altLabel)),
                "domain": domain_iris,
                "range": range_iris,
                "functional": _flag(rdf, subj, OWL.FunctionalProperty),
                "inverseFunctional": _flag(rdf, subj, OWL.InverseFunctionalProperty),
                "symmetric": _flag(rdf, subj, OWL.SymmetricProperty),
                "asymmetric": _flag(rdf, subj, OWL.AsymmetricProperty),
                "transitive": _flag(rdf, subj, OWL.TransitiveProperty),
                "reflexive": _flag(rdf, subj, OWL.ReflexiveProperty),
                "irreflexive": _flag(rdf, subj, OWL.IrreflexiveProperty),
                "namespace": _namespace_of(prop_iri),
            }
            await self._falkor.query(graph_key, merge_object_property(), params)
            stats.object_properties += 1
            for d in domain_iris:
                await self._ensure_class(graph_key, d, class_iris)
                await self._falkor.query(
                    graph_key, merge_domain_edge("ObjectProperty"),
                    {"prop": prop_iri, "klass": d},
                )
            for r in range_iris:
                await self._ensure_class(graph_key, r, class_iris)
                await self._falkor.query(
                    graph_key, merge_range_edge("ObjectProperty"),
                    {"prop": prop_iri, "klass": r},
                )

        # inverseOf edges (only after both endpoints exist)
        for s, _, o in rdf.triples((None, OWL.inverseOf, None)):
            if not isinstance(s, URIRef) or not isinstance(o, URIRef):
                continue
            if str(s) not in obj_prop_iris or str(o) not in obj_prop_iris:
                continue
            await self._falkor.query(
                graph_key, merge_inverse_of(),
                {"a": str(s), "b": str(o), "source": source},
            )
            stats.inverse_of_edges += 1

        # --- 6. Datatype properties --------------------------------------------
        for prop_iri in data_prop_iris:
            subj = URIRef(prop_iri)
            label, labels_arr = _labels_for(rdf, subj)
            domain_iris = [str(o) for o in rdf.objects(subj, RDFS.domain) if isinstance(o, URIRef)]
            range_iris = [str(o) for o in rdf.objects(subj, RDFS.range) if isinstance(o, URIRef)]
            params = {
                "iri": prop_iri,
                "label": label,
                "labelsJson": _encode(labels_arr),
                "commentsJson": _encode(_records_for(rdf, subj, RDFS.comment)),
                "definitionsJson": _encode(_records_for(rdf, subj, SKOS.definition)),
                "prefLabelsJson": _encode(_records_for(rdf, subj, SKOS.prefLabel)),
                "altLabelsJson": _encode(_records_for(rdf, subj, SKOS.altLabel)),
                "domain": domain_iris,
                "range": range_iris,
                "functional": _flag(rdf, subj, OWL.FunctionalProperty),
                "namespace": _namespace_of(prop_iri),
            }
            await self._falkor.query(graph_key, merge_datatype_property(), params)
            stats.datatype_properties += 1
            for d in domain_iris:
                await self._ensure_class(graph_key, d, class_iris)
                await self._falkor.query(
                    graph_key, merge_domain_edge("DatatypeProperty"),
                    {"prop": prop_iri, "klass": d},
                )

        # --- 7. SKOS Concepts --------------------------------------------------
        for concept_iri in concept_iris:
            subj = URIRef(concept_iri)
            pref_labels = _skos_labels_for(rdf, subj, SKOS.prefLabel)
            alt_labels = _skos_labels_for(rdf, subj, SKOS.altLabel)
            # `label` scalar: en prefLabel, else first prefLabel, else rdfs:label
            label_scalar = None
            for rec in pref_labels:
                if (rec.get("lang") or "").startswith("en"):
                    label_scalar = rec["value"]
                    break
            if label_scalar is None and pref_labels:
                label_scalar = pref_labels[0]["value"]
            if label_scalar is None:
                label_scalar, _ = _labels_for(rdf, subj)
            in_scheme = next(
                (str(o) for o in rdf.objects(subj, SKOS.inScheme) if isinstance(o, URIRef)),
                None,
            )
            await self._falkor.query(
                graph_key, merge_concept(),
                {
                    "iri": concept_iri,
                    "prefLabelsJson": _encode(pref_labels),
                    "altLabelsJson": _encode(alt_labels),
                    "definition": _skos_scalar(rdf, subj, SKOS.definition),
                    "notation": _skos_scalar(rdf, subj, SKOS.notation),
                    "scopeNote": _skos_scalar(rdf, subj, SKOS.scopeNote),
                    "example": _skos_scalar(rdf, subj, SKOS.example),
                    "inScheme": in_scheme,
                    "label": label_scalar,
                    "namespace": _namespace_of(concept_iri),
                },
            )
            stats.concepts += 1

        for s, _, o in rdf.triples((None, SKOS.broader, None)):
            if isinstance(s, URIRef) and isinstance(o, URIRef):
                await self._falkor.query(
                    graph_key, merge_broader(),
                    {"narrow": str(s), "broad": str(o), "source": source},
                )
                stats.broader_edges += 1
        for s, _, o in rdf.triples((None, SKOS.narrower, None)):
            # narrower is stored as inverse-of-broader: invert on write.
            if isinstance(s, URIRef) and isinstance(o, URIRef):
                await self._falkor.query(
                    graph_key, merge_broader(),
                    {"narrow": str(o), "broad": str(s), "source": source},
                )
                stats.broader_edges += 1
        for s, _, o in rdf.triples((None, SKOS.related, None)):
            if isinstance(s, URIRef) and isinstance(o, URIRef):
                await self._falkor.query(
                    graph_key, merge_related(),
                    {"a": str(s), "b": str(o), "source": source},
                )
                stats.related_edges += 1

        # --- 8. Individuals (§8) + datatype values (§9) + object assertions (§5a)
        individuals: dict[str, list[str]] = {}
        for s, _, o in rdf.triples((None, RDF.type, None)):
            if not isinstance(s, (URIRef, BNode)) or not isinstance(o, URIRef):
                continue
            if o in meta_types:
                continue
            individuals.setdefault(iri_of(s), []).append(str(o))

        # Pass 1: merge every Individual node + INSTANCE_OF edges.
        # Separate pass is required because REL edges (pass 2) match both
        # endpoints via MATCH and would silently drop if the object doesn't
        # exist yet.
        for ind_iri, types in individuals.items():
            subj = URIRef(ind_iri) if not ind_iri.startswith("urn:bn:") else None
            label, labels_arr = _labels_for(rdf, URIRef(ind_iri)) if subj else (None, [])
            extra_labels = sorted({sanitize_label(t) for t in types})
            await self._falkor.query(
                graph_key,
                merge_individual(extra_labels),
                {
                    "iri": ind_iri,
                    "label": label,
                    "labelsJson": _encode(labels_arr),
                    "classes": types,
                },
            )
            stats.individuals += 1
            for t in types:
                await self._ensure_class(graph_key, t, class_iris)
                await self._falkor.query(
                    graph_key,
                    merge_instance_of(),
                    {"individual": ind_iri, "klass": t, "source": source},
                )
                stats.instance_of_edges += 1

        # Pass 2: datatype-property literals + object-property REL edges.
        for ind_iri in individuals:
            lit_records: list[dict[str, Any]] = []
            for p, o in rdf.predicate_objects(URIRef(ind_iri)):
                if p == RDF.type or p == RDFS.label:
                    continue
                if isinstance(o, Literal):
                    rec = _lit_record(o)
                    rec["property"] = str(p)
                    lit_records.append(rec)
                    stats.literal_entries += 1
                elif isinstance(o, URIRef) and str(o) in individuals:
                    await self._falkor.query(
                        graph_key,
                        merge_rel_between_individuals(),
                        {
                            "subj": ind_iri,
                            "obj": str(o),
                            "property": str(p),
                            "source": source,
                        },
                    )
                    stats.rel_edges += 1
            if lit_records:
                await self._falkor.query(
                    graph_key,
                    set_literals_on_individual(),
                    {"iri": ind_iri, "literalsJson": _encode(lit_records)},
                )

        log.info("rdf_bridge.import.done", graph=graph_key, stats=stats.__dict__)
        return stats

    # ---------- helpers ----------

    async def _upsert_class(self, graph_key: str, rdf: Graph, iri: str) -> None:
        subj = URIRef(iri)
        label, labels_arr = _labels_for(rdf, subj)
        deprecated = any(True for _ in rdf.objects(subj, OWL.deprecated))
        await self._falkor.query(
            graph_key,
            merge_class(),
            {
                "iri": iri,
                "label": label,
                "labelsJson": _encode(labels_arr),
                "commentsJson": _encode(_records_for(rdf, subj, RDFS.comment)),
                "definitionsJson": _encode(_records_for(rdf, subj, SKOS.definition)),
                "prefLabelsJson": _encode(_records_for(rdf, subj, SKOS.prefLabel)),
                "altLabelsJson": _encode(_records_for(rdf, subj, SKOS.altLabel)),
                "deprecated": deprecated,
                "namespace": _namespace_of(iri),
            },
        )

    async def _ensure_class(self, graph_key: str, iri: str, known: set[str]) -> None:
        if iri in known:
            return
        await self._falkor.query(
            graph_key,
            merge_class(),
            {
                "iri": iri,
                "label": None,
                "labelsJson": _encode([]),
                "commentsJson": _encode([]),
                "definitionsJson": _encode([]),
                "prefLabelsJson": _encode([]),
                "altLabelsJson": _encode([]),
                "deprecated": False,
                "namespace": _namespace_of(iri),
            },
        )
        known.add(iri)

    async def _ensure_indexes(self, graph_key: str) -> None:
        await self._falkor.ensure_indexes(
            graph_key,
            labels=[
                "Class",
                "ObjectProperty",
                "DatatypeProperty",
                "Individual",
                "Concept",
                "Restriction",
            ],
        )


def _extract_restriction(
    rdf: Graph, bnode: BNode
) -> tuple[str | None, str | None, str | None, int | None, int | None, str | None]:
    """Return (kind, onProperty, filler, min, max, hasValue) for a restriction bnode."""
    on_property = next(
        (str(o) for o in rdf.objects(bnode, OWL.onProperty) if isinstance(o, URIRef)),
        None,
    )
    kind: str | None = None
    filler: str | None = None
    min_v: int | None = None
    max_v: int | None = None
    has_value: str | None = None

    for k, pred in _RESTR_PREDS.items():
        for obj in rdf.objects(bnode, pred):
            kind = k
            if k in ("someValuesFrom", "allValuesFrom") and isinstance(obj, URIRef):
                filler = str(obj)
            elif k in ("minCardinality", "minQualifiedCardinality") and isinstance(obj, Literal):
                try:
                    min_v = int(str(obj))
                except ValueError:
                    pass
            elif k in ("maxCardinality", "maxQualifiedCardinality") and isinstance(obj, Literal):
                try:
                    max_v = int(str(obj))
                except ValueError:
                    pass
            elif k in ("exactCardinality", "exactQualifiedCardinality") and isinstance(obj, Literal):
                try:
                    n = int(str(obj))
                    min_v = n
                    max_v = n
                except ValueError:
                    pass
            elif k == "hasValue":
                has_value = str(obj)
            break
        if kind:
            break
    return kind, on_property, filler, min_v, max_v, has_value
