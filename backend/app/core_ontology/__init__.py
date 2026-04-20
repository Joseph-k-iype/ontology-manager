"""Workspace-scoped 'core' ontology: the unified :Thing root.

Every class in every project rolls up to `:Thing`. The six top classes
live in the dedicated `core:workspace` FalkorDB graph; auto-anchor
records (which spoke root → which :Thing sibling) live in SQLite so
they never pollute a spoke's TTL export.
"""

from app.core_ontology.anchor import (
    CORE_CLASSES,
    CORE_GRAPH_KEY,
    THING_IRI,
    AnchorRepo,
    auto_anchor_spoke,
)
from app.core_ontology.seed import seed_core_workspace
from app.core_ontology.thing_tree import ThingTreeBuilder

__all__ = [
    "CORE_CLASSES",
    "CORE_GRAPH_KEY",
    "THING_IRI",
    "AnchorRepo",
    "ThingTreeBuilder",
    "auto_anchor_spoke",
    "seed_core_workspace",
]
