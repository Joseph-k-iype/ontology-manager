"""Ontology version snapshots + diff.

A version is a timestamped TTL snapshot of the full (asserted-only) data
graph, persisted in SQLite alongside ontology metadata. Diff is computed
via rdflib set operations on two snapshots.

Inferred edges are filtered out by the serializer at snapshot time, so
running the reasoner doesn't change the snapshot content.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite
from rdflib import Graph
from rdflib.compare import graph_diff

from app.core.exceptions import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.ontology.service import OntologyService
from app.rdf_bridge.parser import parse_rdf_string

log = get_logger(__name__)


@dataclass
class VersionRecord:
    id: int
    ontology_slug: str
    label: str
    triples: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ontologySlug": self.ontology_slug,
            "label": self.label,
            "triples": self.triples,
            "createdAt": self.created_at,
        }


@dataclass
class VersionDiff:
    added: list[str]  # N-Triples lines
    removed: list[str]
    unchanged_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "added": self.added,
            "removed": self.removed,
            "unchangedCount": self.unchanged_count,
        }


class VersionService:
    def __init__(
        self, sqlite_path: str | Path, ontology_service: OntologyService
    ) -> None:
        self._sqlite_path = str(sqlite_path)
        self._ontology = ontology_service

    async def init_db(self) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS ontology_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ontology_slug TEXT NOT NULL,
                    label         TEXT NOT NULL,
                    ttl           TEXT NOT NULL,
                    triples       INTEGER NOT NULL,
                    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (ontology_slug, label)
                );
                CREATE INDEX IF NOT EXISTS idx_versions_slug
                    ON ontology_versions (ontology_slug, created_at DESC);
                """
            )
            await db.commit()

    async def snapshot(self, slug: str, label: str) -> VersionRecord:
        # Ensure ontology exists.
        await self._ontology.get_by_slug(slug)
        ttl_bytes = await self._ontology.export_rdf(slug, format="turtle")
        ttl = ttl_bytes.decode("utf-8")
        graph = parse_rdf_string(ttl, format="turtle")
        triples = len(graph)
        async with aiosqlite.connect(self._sqlite_path) as db:
            try:
                cur = await db.execute(
                    "INSERT INTO ontology_versions (ontology_slug, label, ttl, triples) "
                    "VALUES (?, ?, ?, ?) RETURNING id, created_at",
                    (slug, label, ttl, triples),
                )
                row = await cur.fetchone()
                await db.commit()
            except aiosqlite.IntegrityError as exc:
                raise ConflictError(
                    f"Version '{label}' already exists for ontology {slug}"
                ) from exc
        assert row is not None
        return VersionRecord(
            id=int(row[0]),
            ontology_slug=slug,
            label=label,
            triples=triples,
            created_at=str(row[1]),
        )

    async def list_versions(self, slug: str) -> list[VersionRecord]:
        await self._ontology.get_by_slug(slug)
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT id, label, triples, created_at FROM ontology_versions "
                    "WHERE ontology_slug = ? ORDER BY created_at DESC, id DESC",
                    (slug,),
                )
            ).fetchall()
        return [
            VersionRecord(
                id=int(r["id"]),
                ontology_slug=slug,
                label=r["label"],
                triples=int(r["triples"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    async def get_version_ttl(self, slug: str, version_id: int) -> str:
        await self._ontology.get_by_slug(slug)
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT ttl FROM ontology_versions WHERE id = ? AND ontology_slug = ?",
                    (version_id, slug),
                )
            ).fetchone()
        if row is None:
            raise NotFoundError(f"Version {version_id} not found for {slug}")
        return str(row["ttl"])

    async def delete_version(self, slug: str, version_id: int) -> None:
        await self._ontology.get_by_slug(slug)
        async with aiosqlite.connect(self._sqlite_path) as db:
            cur = await db.execute(
                "DELETE FROM ontology_versions WHERE id = ? AND ontology_slug = ?",
                (version_id, slug),
            )
            await db.commit()
            if cur.rowcount == 0:
                raise NotFoundError(f"Version {version_id} not found for {slug}")

    async def diff(self, slug: str, a_id: int, b_id: int) -> VersionDiff:
        ttl_a = await self.get_version_ttl(slug, a_id)
        ttl_b = await self.get_version_ttl(slug, b_id)
        g_a = parse_rdf_string(ttl_a, format="turtle")
        g_b = parse_rdf_string(ttl_b, format="turtle")
        both, only_a, only_b = graph_diff(g_a, g_b)
        added = _nt_lines(only_b)
        removed = _nt_lines(only_a)
        return VersionDiff(
            added=added, removed=removed, unchanged_count=len(both)
        )

    async def diff_against_current(self, slug: str, version_id: int) -> VersionDiff:
        ttl_snapshot = await self.get_version_ttl(slug, version_id)
        ttl_current = (
            await self._ontology.export_rdf(slug, format="turtle")
        ).decode("utf-8")
        g_prev = parse_rdf_string(ttl_snapshot, format="turtle")
        g_now = parse_rdf_string(ttl_current, format="turtle")
        both, only_prev, only_now = graph_diff(g_prev, g_now)
        return VersionDiff(
            added=_nt_lines(only_now),
            removed=_nt_lines(only_prev),
            unchanged_count=len(both),
        )


def _nt_lines(g: Graph) -> list[str]:
    serialized = g.serialize(format="nt")
    text = serialized if isinstance(serialized, str) else serialized.decode("utf-8")
    return [line for line in (ln.strip() for ln in text.splitlines()) if line]
