"""Auto-anchor a spoke's root classes to :Thing.

A spoke typically has several classes at the top of its own hierarchy
(classes with no `rdfs:subClassOf` parent inside that graph). Without
auto-anchor those roots would be orphans when the Thing Atlas asks
"show me everything". We insert a synthetic record in SQLite that says
"this spoke class rolls up to :Thing (or a specific core sibling)".

Auto-anchor records are workspace metadata — they never round-trip
into a spoke's TTL export. The export path (`rdf_bridge.serializer`)
only reads from the spoke's own graph; we write anchors to SQLite.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite

from app.core.logging import get_logger
from app.core_ontology.seed import (
    AGENT_IRI,
    CORE_CLASSES,
    CORE_GRAPH_KEY,
    EVENT_IRI,
    INFORMATION_OBJECT_IRI,
    LOCATION_IRI,
    PHYSICAL_OBJECT_IRI,
    THING_IRI,
)
from app.falkor.client import FalkorClient

log = get_logger(__name__)

# Re-exports so callers don't need to know about seed.py.
__all__ = [
    "AGENT_IRI",
    "AnchorEdge",
    "AnchorRepo",
    "CORE_CLASSES",
    "CORE_GRAPH_KEY",
    "EVENT_IRI",
    "INFORMATION_OBJECT_IRI",
    "LOCATION_IRI",
    "PHYSICAL_OBJECT_IRI",
    "THING_IRI",
    "auto_anchor_spoke",
]

# Classes whose IRIs should never be auto-anchored (they are already universal).
_SKIP_IRIS = frozenset(
    {
        "http://www.w3.org/2002/07/owl#Thing",
        "http://www.w3.org/2000/01/rdf-schema#Resource",
        *(c["iri"] for c in CORE_CLASSES),
    }
)


@dataclass
class AnchorEdge:
    id: int
    spoke_slug: str
    child_iri: str
    thing_iri: str
    source: str
    activity_iri: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "spokeSlug": self.spoke_slug,
            "childIri": self.child_iri,
            "thingIri": self.thing_iri,
            "source": self.source,
            "activityIri": self.activity_iri,
            "createdAt": self.created_at,
        }


class AnchorRepo:
    def __init__(self, sqlite_path: str | Path) -> None:
        self._sqlite_path = str(sqlite_path)

    async def init_schema(self) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS anchor_edges (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    spoke_slug    TEXT NOT NULL,
                    child_iri     TEXT NOT NULL,
                    thing_iri     TEXT NOT NULL,
                    source        TEXT NOT NULL DEFAULT 'auto-anchor',
                    activity_iri  TEXT,
                    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (spoke_slug, child_iri)
                );
                CREATE INDEX IF NOT EXISTS idx_anchor_slug ON anchor_edges(spoke_slug);
                CREATE INDEX IF NOT EXISTS idx_anchor_thing ON anchor_edges(thing_iri);
                """
            )
            await db.commit()

    async def upsert(
        self,
        *,
        spoke_slug: str,
        child_iri: str,
        thing_iri: str = THING_IRI,
        source: str = "auto-anchor",
        activity_iri: str | None = None,
    ) -> AnchorEdge:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute(
                "INSERT INTO anchor_edges (spoke_slug, child_iri, thing_iri, source, activity_iri) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(spoke_slug, child_iri) DO UPDATE SET "
                "  thing_iri = excluded.thing_iri, "
                "  source = excluded.source, "
                "  activity_iri = excluded.activity_iri",
                (spoke_slug, child_iri, thing_iri, source, activity_iri),
            )
            await db.commit()
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT * FROM anchor_edges WHERE spoke_slug = ? AND child_iri = ?",
                    (spoke_slug, child_iri),
                )
            ).fetchone()
        assert row is not None
        return _row_to_edge(row)

    async def list_for_slug(self, spoke_slug: str) -> list[AnchorEdge]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM anchor_edges WHERE spoke_slug = ? ORDER BY child_iri",
                    (spoke_slug,),
                )
            ).fetchall()
        return [_row_to_edge(r) for r in rows]

    async def list_for_slugs(self, spoke_slugs: list[str]) -> list[AnchorEdge]:
        if not spoke_slugs:
            return []
        placeholders = ",".join("?" * len(spoke_slugs))
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    f"SELECT * FROM anchor_edges WHERE spoke_slug IN ({placeholders}) "
                    "ORDER BY spoke_slug, child_iri",
                    tuple(spoke_slugs),
                )
            ).fetchall()
        return [_row_to_edge(r) for r in rows]

    async def list_all(self) -> list[AnchorEdge]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute("SELECT * FROM anchor_edges ORDER BY spoke_slug, child_iri")
            ).fetchall()
        return [_row_to_edge(r) for r in rows]

    async def delete_for_slug(self, spoke_slug: str) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute("DELETE FROM anchor_edges WHERE spoke_slug = ?", (spoke_slug,))
            await db.commit()


def _row_to_edge(row: Any) -> AnchorEdge:
    return AnchorEdge(
        id=row["id"],
        spoke_slug=row["spoke_slug"],
        child_iri=row["child_iri"],
        thing_iri=row["thing_iri"],
        source=row["source"],
        activity_iri=row["activity_iri"],
        created_at=row["created_at"],
    )


# ---------- auto-anchor entry point ----------


async def _top_level_classes(falkor: FalkorClient, graph_key: str) -> list[str]:
    """Return IRIs of classes in `graph_key` with no `SUBCLASS_OF` parent.

    Excludes the built-in skip set (owl:Thing, rdfs:Resource, the six
    core classes themselves) and excludes :Restriction nodes.
    """
    rows = await falkor.query(
        graph_key,
        """
        MATCH (c:Class)
        WHERE c.iri IS NOT NULL
          AND NOT (c)-[:SUBCLASS_OF]->(:Class)
          AND NOT (c)-[:SUBCLASS_OF]->(:Restriction)
          AND NOT c.iri IN $skip
        RETURN c.iri AS iri
        ORDER BY c.iri
        """,
        {"skip": list(_SKIP_IRIS)},
    )
    return [r["iri"] for r in rows if r.get("iri")]


async def auto_anchor_spoke(
    *,
    falkor: FalkorClient,
    anchor_repo: AnchorRepo,
    spoke_slug: str,
    spoke_graph_key: str,
    activity_iri: str | None = None,
    default_thing_iri: str = THING_IRI,
) -> list[AnchorEdge]:
    """Find top-level classes in the spoke and anchor each to :Thing.

    Idempotent — re-running on the same spoke refreshes the anchor set
    without creating duplicates. Returns the list of anchor edges now
    in effect for this spoke.
    """
    roots = await _top_level_classes(falkor, spoke_graph_key)
    edges: list[AnchorEdge] = []
    for root in roots:
        edge = await anchor_repo.upsert(
            spoke_slug=spoke_slug,
            child_iri=root,
            thing_iri=default_thing_iri,
            source="auto-anchor",
            activity_iri=activity_iri,
        )
        edges.append(edge)
    log.info(
        "core_ontology.auto_anchor",
        spoke=spoke_slug,
        anchored=len(edges),
        default_thing=default_thing_iri,
    )
    return edges
