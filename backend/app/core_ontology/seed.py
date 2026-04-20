"""Seed the workspace-scoped 'core' FalkorDB graph.

One idempotent call writes the six universal classes (Thing + five
siblings) into `core:workspace`. Everything else rolls up to these via
auto-anchor records in SQLite.
"""

from __future__ import annotations

import json

from app.core.logging import get_logger
from app.falkor.client import FalkorClient

log = get_logger(__name__)

CORE_GRAPH_KEY = "core:workspace"
CORE_NS = "https://semlayer.local/core#"

THING_IRI = f"{CORE_NS}Thing"
EVENT_IRI = f"{CORE_NS}Event"
AGENT_IRI = f"{CORE_NS}Agent"
PHYSICAL_OBJECT_IRI = f"{CORE_NS}PhysicalObject"
INFORMATION_OBJECT_IRI = f"{CORE_NS}InformationObject"
LOCATION_IRI = f"{CORE_NS}Location"

CORE_CLASSES: list[dict[str, object]] = [
    {
        "iri": THING_IRI,
        "label": "Thing",
        "definition": "The universal superclass. Every class in every project rolls up to :Thing.",
        "parent": None,
    },
    {
        "iri": EVENT_IRI,
        "label": "Event",
        "definition": "Something that happens at a place and time — transactions, deliveries, "
        "alerts, appointments.",
        "parent": THING_IRI,
    },
    {
        "iri": AGENT_IRI,
        "label": "Agent",
        "definition": "Someone or something that can act — people, organizations, automated "
        "systems.",
        "parent": THING_IRI,
    },
    {
        "iri": PHYSICAL_OBJECT_IRI,
        "label": "PhysicalObject",
        "definition": "A tangible thing with mass and extent — products, equipment, buildings.",
        "parent": THING_IRI,
    },
    {
        "iri": INFORMATION_OBJECT_IRI,
        "label": "InformationObject",
        "definition": "Information content without physical form — documents, records, messages, "
        "schemas.",
        "parent": THING_IRI,
    },
    {
        "iri": LOCATION_IRI,
        "label": "Location",
        "definition": "A place, region, or coordinate.",
        "parent": THING_IRI,
    },
]


async def seed_core_workspace(falkor: FalkorClient) -> None:
    """Idempotently create the six core classes + their SUBCLASS_OF edges."""

    for cls in CORE_CLASSES:
        iri = cls["iri"]
        label = cls["label"]
        definition = cls["definition"]
        namespace = CORE_NS
        definitions_json = json.dumps([{"value": definition, "lang": "en"}])
        labels_json = json.dumps([{"value": label, "lang": "en"}])
        # Merge the class node; idempotent on restart.
        await falkor.query(
            CORE_GRAPH_KEY,
            """
            MERGE (c:Class {iri: $iri})
            SET c.label = $label,
                c.namespace = $namespace,
                c.labelsJson = $labelsJson,
                c.definitionsJson = $definitionsJson,
                c.deprecated = false,
                c.isCore = true
            RETURN c.iri AS iri
            """,
            {
                "iri": iri,
                "label": label,
                "namespace": namespace,
                "labelsJson": labels_json,
                "definitionsJson": definitions_json,
            },
        )
        parent = cls["parent"]
        if parent is not None:
            await falkor.query(
                CORE_GRAPH_KEY,
                """
                MATCH (child:Class {iri: $child})
                MATCH (parent:Class {iri: $parent})
                MERGE (child)-[r:SUBCLASS_OF]->(parent)
                SET r.inferred = false,
                    r.source = 'core'
                """,
                {"child": iri, "parent": parent},
            )
    log.info("core_ontology.seeded", graph=CORE_GRAPH_KEY, count=len(CORE_CLASSES))
