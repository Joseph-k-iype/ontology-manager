"""Build the unified class tree rooted at :Thing.

The tree merges:
  - The six core classes from `core:workspace`.
  - Every class in every in-scope spoke (`onto:<slug>`).
  - Anchor edges from SQLite that connect spoke roots to :Thing or a
    chosen core sibling.

Scope is either the whole workspace or a single project (via
`project_ontologies`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.logging import get_logger
from app.core_ontology.anchor import AnchorEdge, AnchorRepo
from app.core_ontology.seed import CORE_GRAPH_KEY, THING_IRI
from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService
from app.projects.service import ProjectService

log = get_logger(__name__)


@dataclass
class TreeNode:
    iri: str
    label: str | None
    definition: str | None
    slug: str  # "core" for core classes, else the ontology slug
    source: str  # "core" | "spoke" | "hub"
    project_ids: list[int] = field(default_factory=list)
    depth: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "iri": self.iri,
            "label": self.label,
            "definition": self.definition,
            "slug": self.slug,
            "source": self.source,
            "projectIds": self.project_ids,
            "depth": self.depth,
        }


@dataclass
class TreeEdge:
    parent_iri: str
    child_iri: str
    source: str  # "core" | "subclass" | "auto-anchor" | "user-anchor"

    def to_dict(self) -> dict[str, Any]:
        return {
            "parentIri": self.parent_iri,
            "childIri": self.child_iri,
            "source": self.source,
        }


@dataclass
class ThingTreeResponse:
    root_iri: str
    nodes: list[TreeNode]
    edges: list[TreeEdge]
    project_id: int | None = None
    depth_limit: int | None = None
    node_limit: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rootIri": self.root_iri,
            "projectId": self.project_id,
            "depthLimit": self.depth_limit,
            "nodeLimit": self.node_limit,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
        }


class ThingTreeBuilder:
    def __init__(
        self,
        *,
        falkor: FalkorClient,
        ontology_service: OntologyService,
        project_service: ProjectService,
        anchor_repo: AnchorRepo,
    ) -> None:
        self._falkor = falkor
        self._ontology = ontology_service
        self._projects = project_service
        self._anchors = anchor_repo

    async def build(
        self,
        *,
        project_id: int | None = None,
        depth: int | None = None,
        node_limit: int = 5000,
    ) -> ThingTreeResponse:
        """Build the unified class tree.

        If `project_id` is set, only spokes attached to that project are
        included (plus their attached hub, if any).
        """

        in_scope_slugs: set[str] | None = None
        ontology_roles: dict[str, str] = {}
        slug_to_project_ids: dict[str, list[int]] = {}

        if project_id is not None:
            pos = await self._projects.list_project_ontologies(project_id)
            in_scope_slugs = {po.ontology_slug for po in pos}
            for po in pos:
                ontology_roles[po.ontology_slug] = po.role
                slug_to_project_ids.setdefault(po.ontology_slug, []).append(project_id)
        else:
            # Whole workspace — every known ontology counts.
            for ont in await self._ontology.list():
                ontology_roles[ont.slug] = ont.role
            for ont_slug, role in ontology_roles.items():
                pos = await self._projects.list_projects_for_ontology(ont_slug)
                slug_to_project_ids[ont_slug] = [p.project_id for p in pos]

        # ---------- 1. Core classes ----------
        core_rows = await self._falkor.query(
            CORE_GRAPH_KEY,
            "MATCH (c:Class) "
            "OPTIONAL MATCH (c)-[:SUBCLASS_OF]->(p:Class) "
            "RETURN c.iri AS iri, c.label AS label, c.definitionsJson AS definitions, "
            "p.iri AS parent",
        )
        nodes: dict[str, TreeNode] = {}
        edges: list[TreeEdge] = []
        for r in core_rows:
            iri = r["iri"]
            nodes[iri] = TreeNode(
                iri=iri,
                label=r.get("label") or _local_name(iri),
                definition=_first_json_value(r.get("definitions")),
                slug="core",
                source="core",
                project_ids=[],
                depth=0,  # depth set below after topology walk
            )
            parent = r.get("parent")
            if parent:
                edges.append(TreeEdge(parent_iri=parent, child_iri=iri, source="core"))

        # If somehow Thing is missing (core not seeded yet), inject a placeholder.
        if THING_IRI not in nodes:
            nodes[THING_IRI] = TreeNode(
                iri=THING_IRI,
                label="Thing",
                definition="The universal superclass.",
                slug="core",
                source="core",
                project_ids=[],
                depth=0,
            )

        # ---------- 2. Anchor edges (spoke root → core sibling) ----------
        if in_scope_slugs is None:
            anchors: list[AnchorEdge] = await self._anchors.list_all()
        else:
            anchors = await self._anchors.list_for_slugs(sorted(in_scope_slugs))

        # ---------- 3. In-scope ontology classes + SUBCLASS_OF edges ----------
        ontology_slugs_to_load = (
            in_scope_slugs
            if in_scope_slugs is not None
            else set(ontology_roles.keys())
        )
        for slug in ontology_slugs_to_load:
            try:
                ont = await self._ontology.get_by_slug(slug)
            except Exception as exc:  # noqa: BLE001
                log.warning("thing_tree.slug_missing", slug=slug, err=str(exc))
                continue
            role = ontology_roles.get(slug, ont.role)
            source = "hub" if role == "hub" else "spoke"
            rows = await self._falkor.query(
                ont.graph_key(),
                "MATCH (c:Class) "
                "OPTIONAL MATCH (c)-[r:SUBCLASS_OF]->(p:Class) "
                "WHERE coalesce(r.inferred, false) = false "
                "RETURN c.iri AS iri, c.label AS label, c.definitionsJson AS definitions, "
                "p.iri AS parent",
            )
            for r in rows:
                iri = r.get("iri")
                if not iri:
                    continue
                if iri not in nodes:
                    nodes[iri] = TreeNode(
                        iri=iri,
                        label=r.get("label") or _local_name(iri),
                        definition=_first_json_value(r.get("definitions")),
                        slug=slug,
                        source=source,
                        project_ids=slug_to_project_ids.get(slug, []),
                        depth=0,
                    )
                else:
                    # Merge: a class in two ontologies (unlikely) keeps its first slug.
                    pids = set(nodes[iri].project_ids)
                    pids.update(slug_to_project_ids.get(slug, []))
                    nodes[iri].project_ids = sorted(pids)
                parent = r.get("parent")
                if parent:
                    edges.append(TreeEdge(parent_iri=parent, child_iri=iri, source="subclass"))

        for a in anchors:
            # Anchor source classes must exist as nodes already (they were
            # loaded with the spoke). If the spoke isn't in scope, skip.
            if a.child_iri not in nodes:
                continue
            if a.thing_iri not in nodes:
                # Thing_iri should always be a core node; guard anyway.
                continue
            edges.append(
                TreeEdge(
                    parent_iri=a.thing_iri,
                    child_iri=a.child_iri,
                    source=a.source,
                )
            )

        # ---------- 4. Orphan sweep: any remaining top-level loaded node without
        #              a path up to :Thing gets a synthetic edge (only if we own
        #              no auto-anchor for it yet). This keeps the atlas reachable.
        parent_map: dict[str, set[str]] = {}
        for e in edges:
            parent_map.setdefault(e.child_iri, set()).add(e.parent_iri)

        def _reaches_thing(iri: str, seen: set[str]) -> bool:
            if iri == THING_IRI:
                return True
            if iri in seen:
                return False
            seen.add(iri)
            for p in parent_map.get(iri, ()):
                if _reaches_thing(p, seen):
                    return True
            return False

        for iri, node in nodes.items():
            if node.source == "core":
                continue
            if _reaches_thing(iri, set()):
                continue
            if not parent_map.get(iri):
                edges.append(
                    TreeEdge(parent_iri=THING_IRI, child_iri=iri, source="auto-anchor")
                )
                parent_map.setdefault(iri, set()).add(THING_IRI)

        # ---------- 5. Depth computation (BFS from :Thing) ----------
        depth_map = {THING_IRI: 0}
        frontier = [THING_IRI]
        # Build reverse index: parent → [children]
        child_index: dict[str, list[str]] = {}
        for e in edges:
            child_index.setdefault(e.parent_iri, []).append(e.child_iri)
        while frontier:
            nxt: list[str] = []
            for p in frontier:
                for c in child_index.get(p, []):
                    if c in depth_map:
                        continue
                    depth_map[c] = depth_map[p] + 1
                    nxt.append(c)
            frontier = nxt
        for iri, node in nodes.items():
            node.depth = depth_map.get(iri, 99)

        # ---------- 6. Apply depth + node limits ----------
        if depth is not None:
            nodes = {iri: n for iri, n in nodes.items() if n.depth <= depth}
        if len(nodes) > node_limit:
            # Deterministic truncation: nearest to :Thing wins.
            ordered = sorted(nodes.values(), key=lambda n: (n.depth, n.iri))
            nodes = {n.iri: n for n in ordered[:node_limit]}
        kept = set(nodes.keys())
        edges = [e for e in edges if e.parent_iri in kept and e.child_iri in kept]

        # De-duplicate edges.
        seen_edges: set[tuple[str, str, str]] = set()
        deduped: list[TreeEdge] = []
        for e in edges:
            key = (e.parent_iri, e.child_iri, e.source)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            deduped.append(e)

        return ThingTreeResponse(
            root_iri=THING_IRI,
            nodes=sorted(nodes.values(), key=lambda n: (n.depth, n.label or n.iri)),
            edges=deduped,
            project_id=project_id,
            depth_limit=depth,
            node_limit=node_limit,
        )


def _local_name(iri: str) -> str:
    for sep in ("#", "/"):
        idx = iri.rfind(sep)
        if idx != -1 and idx < len(iri) - 1:
            return iri[idx + 1 :]
    return iri


def _first_json_value(raw: Any) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        import json

        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and item.get("value"):
                return str(item["value"])
    return None
