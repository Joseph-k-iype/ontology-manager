"""Parameterized Cypher builders.

Every Cypher string in the app is constructed here. User input is always
bound via `$param` so it cannot be concatenated into the query text.
"""

from __future__ import annotations

import re

# Cypher identifier regex — used to sanitize dynamic labels.
_IDENT_RE = re.compile(r"[^A-Za-z0-9_]")


def sanitize_label(name: str) -> str:
    """Sanitize an IRI local name into a valid Cypher label (RDF_LPG_MAPPING.md §19)."""
    if not name:
        return "Unnamed"
    local = name.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    cleaned = _IDENT_RE.sub("_", local)
    if cleaned and cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return cleaned or "Unnamed"


def merge_class() -> str:
    """MERGE a :Class node by IRI and set/update its scalar + JSON-encoded label/comment/definition arrays."""
    return """
    MERGE (c:Class {iri: $iri})
    SET c.label = $label,
        c.labelsJson = $labelsJson,
        c.commentsJson = $commentsJson,
        c.definitionsJson = $definitionsJson,
        c.prefLabelsJson = $prefLabelsJson,
        c.altLabelsJson = $altLabelsJson,
        c.deprecated = $deprecated,
        c.namespace = $namespace
    RETURN c.iri AS iri
    """.strip()


def merge_object_property() -> str:
    return """
    MERGE (p:ObjectProperty {iri: $iri})
    SET p.label = $label,
        p.labelsJson = $labelsJson,
        p.commentsJson = $commentsJson,
        p.definitionsJson = $definitionsJson,
        p.prefLabelsJson = $prefLabelsJson,
        p.altLabelsJson = $altLabelsJson,
        p.domain = $domain,
        p.range = $range,
        p.functional = $functional,
        p.inverseFunctional = $inverseFunctional,
        p.symmetric = $symmetric,
        p.asymmetric = $asymmetric,
        p.transitive = $transitive,
        p.reflexive = $reflexive,
        p.irreflexive = $irreflexive,
        p.namespace = $namespace
    RETURN p.iri AS iri
    """.strip()


def merge_datatype_property() -> str:
    return """
    MERGE (p:DatatypeProperty {iri: $iri})
    SET p.label = $label,
        p.labelsJson = $labelsJson,
        p.commentsJson = $commentsJson,
        p.definitionsJson = $definitionsJson,
        p.prefLabelsJson = $prefLabelsJson,
        p.altLabelsJson = $altLabelsJson,
        p.domain = $domain,
        p.range = $range,
        p.functional = $functional,
        p.namespace = $namespace
    RETURN p.iri AS iri
    """.strip()


def merge_domain_edge(property_label: str) -> str:
    """MERGE (:<PropertyLabel>)-[:DOMAIN]->(:Class). PropertyLabel is ObjectProperty or DatatypeProperty."""
    return f"""
    MATCH (p:{property_label} {{iri: $prop}}), (c:Class {{iri: $klass}})
    MERGE (p)-[:DOMAIN]->(c)
    RETURN p.iri AS prop, c.iri AS klass
    """.strip()


def merge_range_edge(property_label: str) -> str:
    return f"""
    MATCH (p:{property_label} {{iri: $prop}}), (c:Class {{iri: $klass}})
    MERGE (p)-[:RANGE]->(c)
    RETURN p.iri AS prop, c.iri AS klass
    """.strip()


def merge_equivalent_class() -> str:
    return """
    MATCH (a:Class {iri: $a}), (b:Class {iri: $b})
    MERGE (a)-[r:EQUIVALENT_CLASS]->(b)
    ON CREATE SET r.bidirectional = true, r.source = $source, r.inferred = false
    RETURN a.iri AS a, b.iri AS b
    """.strip()


def merge_disjoint_with() -> str:
    return """
    MATCH (a:Class {iri: $a}), (b:Class {iri: $b})
    MERGE (a)-[r:DISJOINT_WITH]->(b)
    ON CREATE SET r.source = $source, r.inferred = false
    RETURN a.iri AS a, b.iri AS b
    """.strip()


def merge_inverse_of() -> str:
    return """
    MATCH (a:ObjectProperty {iri: $a}), (b:ObjectProperty {iri: $b})
    MERGE (a)-[r:INVERSE_OF]->(b)
    ON CREATE SET r.source = $source, r.inferred = false
    RETURN a.iri AS a, b.iri AS b
    """.strip()


def merge_restriction() -> str:
    """MERGE a :Restriction node with its axiom properties. IRI is the deterministic bnode URN."""
    return """
    MERGE (r:Restriction {iri: $iri})
    SET r.kind = $kind,
        r.onProperty = $onProperty,
        r.filler = $filler,
        r.min = $min,
        r.max = $max,
        r.hasValue = $hasValue,
        r.isBlank = true
    RETURN r.iri AS iri
    """.strip()


def merge_subclass_of_restriction() -> str:
    """Edge from a named class to an anonymous restriction (sec §7)."""
    return """
    MATCH (child:Class {iri: $child}), (parent:Restriction {iri: $parent})
    MERGE (child)-[r:SUBCLASS_OF]->(parent)
    ON CREATE SET r.inferred = false, r.source = $source
    RETURN child.iri AS child, parent.iri AS parent
    """.strip()


def merge_concept() -> str:
    return """
    MERGE (c:Concept {iri: $iri})
    SET c.prefLabelsJson = $prefLabelsJson,
        c.altLabelsJson = $altLabelsJson,
        c.definition = $definition,
        c.notation = $notation,
        c.scopeNote = $scopeNote,
        c.example = $example,
        c.inScheme = $inScheme,
        c.label = $label,
        c.namespace = $namespace
    RETURN c.iri AS iri
    """.strip()


def merge_broader() -> str:
    return """
    MATCH (a:Concept {iri: $narrow}), (b:Concept {iri: $broad})
    MERGE (a)-[r:BROADER]->(b)
    ON CREATE SET r.source = $source, r.inferred = false
    RETURN a.iri AS a, b.iri AS b
    """.strip()


def merge_related() -> str:
    return """
    MATCH (a:Concept {iri: $a}), (b:Concept {iri: $b})
    MERGE (a)-[r:RELATED]->(b)
    ON CREATE SET r.source = $source, r.inferred = false
    RETURN a.iri AS a, b.iri AS b
    """.strip()


def merge_rel_between_individuals() -> str:
    """Object-property assertion between two individuals (§5a)."""
    return """
    MATCH (a:Individual {iri: $subj}), (b:Individual {iri: $obj})
    MERGE (a)-[r:REL {property: $property}]->(b)
    ON CREATE SET r.source = $source, r.inferred = false
    RETURN a.iri AS subj, b.iri AS obj
    """.strip()


def set_literals_on_individual() -> str:
    """Overwrite the JSON-encoded `literalsJson` string on an Individual (§9)."""
    return """
    MATCH (i:Individual {iri: $iri})
    SET i.literalsJson = $literalsJson
    RETURN i.iri AS iri
    """.strip()


def merge_subclass_of() -> str:
    """MERGE a :SUBCLASS_OF edge between two :Class nodes (both must already exist)."""
    return """
    MATCH (child:Class {iri: $child}), (parent:Class {iri: $parent})
    MERGE (child)-[r:SUBCLASS_OF]->(parent)
    ON CREATE SET r.inferred = $inferred, r.source = $source
    RETURN child.iri AS child, parent.iri AS parent
    """.strip()


def merge_individual(extra_labels: list[str]) -> str:
    """MERGE an :Individual node with optional extra labels for each asserted type.

    `extra_labels` must already be passed through `sanitize_label`.
    """
    labels_clause = "".join(f":{lbl}" for lbl in extra_labels)
    return f"""
    MERGE (i:Individual{labels_clause} {{iri: $iri}})
    SET i.label = $label,
        i.labelsJson = $labelsJson,
        i.classes = $classes
    RETURN i.iri AS iri
    """.strip()


def merge_instance_of() -> str:
    return """
    MATCH (i:Individual {iri: $individual}), (c:Class {iri: $klass})
    MERGE (i)-[r:INSTANCE_OF]->(c)
    ON CREATE SET r.source = $source
    RETURN i.iri AS individual, c.iri AS class
    """.strip()


def delete_class() -> str:
    """DETACH DELETE a :Class node by IRI. Cascades all edges but does not cascade subclasses."""
    return """
    MATCH (c:Class {iri: $iri})
    DETACH DELETE c
    """.strip()


def delete_object_property() -> str:
    return """
    MATCH (p:ObjectProperty {iri: $iri})
    DETACH DELETE p
    """.strip()


def delete_datatype_property() -> str:
    return """
    MATCH (p:DatatypeProperty {iri: $iri})
    DETACH DELETE p
    """.strip()


def delete_individual() -> str:
    return """
    MATCH (i:Individual {iri: $iri})
    DETACH DELETE i
    """.strip()


def get_class_detail() -> str:
    """Fetch all scalar + JSON-record fields for one class."""
    return """
    MATCH (c:Class {iri: $iri})
    OPTIONAL MATCH (c)-[:SUBCLASS_OF]->(p:Class)
    WITH c, collect(p.iri) AS parents
    RETURN c.iri AS iri, c.label AS label, c.labelsJson AS labels,
           c.commentsJson AS comments, c.definitionsJson AS definitions,
           c.prefLabelsJson AS prefLabels, c.altLabelsJson AS altLabels,
           c.deprecated AS deprecated, parents
    """.strip()


def count_subclasses() -> str:
    return """
    MATCH (:Class)-[:SUBCLASS_OF]->(c:Class {iri: $iri})
    RETURN count(*) AS n
    """.strip()


def count_instances() -> str:
    return """
    MATCH (:Individual)-[:INSTANCE_OF]->(c:Class {iri: $iri})
    RETURN count(*) AS n
    """.strip()


def get_class_tree() -> str:
    """Return (child_iri, parent_iri, label) tuples for the whole ontology."""
    return """
    MATCH (c:Class)
    OPTIONAL MATCH (c)-[:SUBCLASS_OF]->(parent:Class)
    RETURN c.iri AS iri, c.label AS label, c.definition AS definition, parent.iri AS parent
    """.strip()


def list_ontologies() -> str:
    """Count classes/props/individuals in a graph for summary display."""
    return """
    MATCH (c:Class) WITH count(c) AS classes
    OPTIONAL MATCH (p:ObjectProperty) WITH classes, count(p) AS object_props
    OPTIONAL MATCH (d:DatatypeProperty) WITH classes, object_props, count(d) AS datatype_props
    OPTIONAL MATCH (i:Individual) WITH classes, object_props, datatype_props, count(i) AS individuals
    RETURN classes, object_props, datatype_props, individuals
    """.strip()
