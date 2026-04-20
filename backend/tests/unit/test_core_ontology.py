"""Unit tests for the unified-Thing root (Phase 10).

Uses a fake FalkorClient that records mutations per graph-key and
replays them on query. Keeps the tests hermetic (no FalkorDB, no
docker) while still exercising the real SQL + Cypher string contracts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from app.core_ontology.anchor import (
    AnchorEdge,
    AnchorRepo,
    auto_anchor_spoke,
)
from app.core_ontology.seed import (
    CORE_CLASSES,
    CORE_GRAPH_KEY,
    THING_IRI,
    seed_core_workspace,
)


# ---------- fake FalkorDB ----------


@dataclass
class _Row(dict):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

    def __getattr__(self, name: str) -> Any:
        return self[name]


@dataclass
class _Graph:
    classes: dict[str, dict[str, Any]] = field(default_factory=dict)
    subclass_edges: set[tuple[str, str]] = field(default_factory=set)  # (child, parent)
    restriction_edges: set[tuple[str, str]] = field(default_factory=set)  # (class, restriction)


class FakeFalkor:
    """Minimal in-memory FalkorDB stub for Phase 10 tests."""

    def __init__(self) -> None:
        self.graphs: dict[str, _Graph] = {}

    def _g(self, key: str) -> _Graph:
        return self.graphs.setdefault(key, _Graph())

    def seed_class(
        self,
        graph_key: str,
        iri: str,
        *,
        label: str | None = None,
        definition: str | None = None,
        parent_iri: str | None = None,
    ) -> None:
        g = self._g(graph_key)
        g.classes[iri] = {
            "iri": iri,
            "label": label,
            "definitionsJson": (
                f'[{{"value": {definition!r}, "lang": "en"}}]' if definition else None
            ),
        }
        if parent_iri is not None:
            # Ensure parent exists as a node even if empty.
            g.classes.setdefault(parent_iri, {"iri": parent_iri, "label": None, "definitionsJson": None})
            g.subclass_edges.add((iri, parent_iri))

    async def query(
        self,
        graph_key: str,
        cypher: str,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        params = params or {}
        g = self._g(graph_key)

        # --- seed MERGE (Class) ---
        if "MERGE (c:Class {iri: $iri})" in cypher and "RETURN c.iri" in cypher:
            iri = params["iri"]
            g.classes[iri] = {
                "iri": iri,
                "label": params.get("label"),
                "definitionsJson": params.get("definitionsJson"),
                "labelsJson": params.get("labelsJson"),
                "isCore": True,
            }
            return [{"iri": iri}]

        # --- seed MERGE (subclass) ---
        if "MERGE (child)-[r:SUBCLASS_OF]->(parent)" in cypher:
            child = params["child"]
            parent = params["parent"]
            g.classes.setdefault(child, {"iri": child})
            g.classes.setdefault(parent, {"iri": parent})
            g.subclass_edges.add((child, parent))
            return []

        # --- top-level class discovery ---
        if "NOT (c)-[:SUBCLASS_OF]->(:Class)" in cypher:
            skip = set(params.get("skip", []))
            out: list[dict[str, Any]] = []
            for iri, _data in g.classes.items():
                if iri in skip:
                    continue
                has_class_parent = any(child == iri for (child, _parent) in g.subclass_edges)
                if not has_class_parent:
                    out.append({"iri": iri})
            out.sort(key=lambda r: r["iri"])
            return out

        # --- core/spoke listing with OPTIONAL MATCH parent ---
        if "MATCH (c:Class)" in cypher and "OPTIONAL MATCH (c)-[:SUBCLASS_OF]->(p:Class)" in cypher:
            results: list[dict[str, Any]] = []
            for iri, data in g.classes.items():
                parents = [p for (ch, p) in g.subclass_edges if ch == iri]
                if parents:
                    for p in parents:
                        results.append(
                            {
                                "iri": iri,
                                "label": data.get("label"),
                                "definitions": data.get("definitionsJson"),
                                "parent": p,
                            }
                        )
                else:
                    results.append(
                        {
                            "iri": iri,
                            "label": data.get("label"),
                            "definitions": data.get("definitionsJson"),
                            "parent": None,
                        }
                    )
            return results

        # --- spoke listing with OPTIONAL MATCH + inferred filter ---
        if "OPTIONAL MATCH (c)-[r:SUBCLASS_OF]->(p:Class)" in cypher:
            results: list[dict[str, Any]] = []
            for iri, data in g.classes.items():
                parents = [p for (ch, p) in g.subclass_edges if ch == iri]
                if parents:
                    for p in parents:
                        results.append(
                            {
                                "iri": iri,
                                "label": data.get("label"),
                                "definitions": data.get("definitionsJson"),
                                "parent": p,
                            }
                        )
                else:
                    results.append(
                        {
                            "iri": iri,
                            "label": data.get("label"),
                            "definitions": data.get("definitionsJson"),
                            "parent": None,
                        }
                    )
            return results

        return []


# ---------- AnchorRepo tests ----------


@pytest.fixture
async def repo(tmp_path: Path) -> AnchorRepo:
    r = AnchorRepo(tmp_path / "anchors.db")
    await r.init_schema()
    return r


@pytest.mark.asyncio
async def test_anchor_upsert_idempotent(repo: AnchorRepo) -> None:
    a = await repo.upsert(spoke_slug="clinical-care", child_iri="ex:Patient")
    b = await repo.upsert(spoke_slug="clinical-care", child_iri="ex:Patient")
    assert a.id == b.id  # UNIQUE (slug, iri) preserved


@pytest.mark.asyncio
async def test_anchor_list_for_slug(repo: AnchorRepo) -> None:
    await repo.upsert(spoke_slug="s1", child_iri="ex:A")
    await repo.upsert(spoke_slug="s1", child_iri="ex:B")
    await repo.upsert(spoke_slug="s2", child_iri="ex:C")
    s1 = await repo.list_for_slug("s1")
    assert {e.child_iri for e in s1} == {"ex:A", "ex:B"}


@pytest.mark.asyncio
async def test_anchor_rehome_flips_source(repo: AnchorRepo) -> None:
    e1 = await repo.upsert(
        spoke_slug="s", child_iri="ex:X", source="auto-anchor"
    )
    assert e1.source == "auto-anchor"
    e2 = await repo.upsert(
        spoke_slug="s",
        child_iri="ex:X",
        thing_iri="https://semlayer.local/core#Agent",
        source="user-anchor",
    )
    assert e2.id == e1.id
    assert e2.source == "user-anchor"
    assert e2.thing_iri.endswith("#Agent")


# ---------- auto_anchor_spoke tests ----------


@pytest.mark.asyncio
async def test_auto_anchor_finds_spoke_roots(repo: AnchorRepo, tmp_path: Path) -> None:
    falkor = FakeFalkor()
    falkor.seed_class("onto:clinical-care", "ex:Person")  # root 1
    falkor.seed_class("onto:clinical-care", "ex:Patient", parent_iri="ex:Person")
    falkor.seed_class("onto:clinical-care", "ex:Organization")  # root 2
    falkor.seed_class("onto:clinical-care", "ex:Hospital", parent_iri="ex:Organization")

    edges = await auto_anchor_spoke(
        falkor=falkor,
        anchor_repo=repo,
        spoke_slug="clinical-care",
        spoke_graph_key="onto:clinical-care",
    )
    child_iris = {e.child_iri for e in edges}
    assert child_iris == {"ex:Person", "ex:Organization"}
    # Every edge points to :Thing by default.
    assert all(e.thing_iri == THING_IRI for e in edges)


@pytest.mark.asyncio
async def test_auto_anchor_skips_owl_thing_and_core(
    repo: AnchorRepo, tmp_path: Path
) -> None:
    falkor = FakeFalkor()
    falkor.seed_class("onto:x", "http://www.w3.org/2002/07/owl#Thing")
    falkor.seed_class("onto:x", THING_IRI)
    falkor.seed_class("onto:x", "ex:RealRoot")

    edges = await auto_anchor_spoke(
        falkor=falkor,
        anchor_repo=repo,
        spoke_slug="x",
        spoke_graph_key="onto:x",
    )
    assert {e.child_iri for e in edges} == {"ex:RealRoot"}


@pytest.mark.asyncio
async def test_auto_anchor_idempotent_on_reimport(
    repo: AnchorRepo, tmp_path: Path
) -> None:
    falkor = FakeFalkor()
    falkor.seed_class("onto:x", "ex:Root")
    a = await auto_anchor_spoke(
        falkor=falkor, anchor_repo=repo, spoke_slug="x", spoke_graph_key="onto:x"
    )
    b = await auto_anchor_spoke(
        falkor=falkor, anchor_repo=repo, spoke_slug="x", spoke_graph_key="onto:x"
    )
    assert len(a) == len(b) == 1
    assert a[0].id == b[0].id


# ---------- seed_core_workspace tests ----------


@pytest.mark.asyncio
async def test_seed_core_workspace_creates_six_classes() -> None:
    falkor = FakeFalkor()
    await seed_core_workspace(falkor)
    g = falkor.graphs[CORE_GRAPH_KEY]
    core_iris = {c["iri"] for c in CORE_CLASSES}
    assert set(g.classes.keys()) == core_iris
    # Each non-Thing class has an edge UP to Thing.
    for c in CORE_CLASSES:
        if c["parent"] is None:
            continue
        assert (c["iri"], c["parent"]) in g.subclass_edges
