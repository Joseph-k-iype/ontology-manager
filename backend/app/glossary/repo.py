"""SQLite store for steward-maintained glossary-term status."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

from app.glossary.models import GlossaryStatus, GlossaryStatusRecord


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class GlossaryRepo:
    """Persistence for `term_iri → (status, actor, note, updated_at)`.

    The glossary itself is derived from the ontology graphs on every
    read; this repo only holds the workflow state so a steward can
    promote/deprecate terms without touching the graph.
    """

    def __init__(self, sqlite_path: Path | str) -> None:
        self._path = Path(sqlite_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def init_schema(self) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS glossary_status (
                    term_iri    TEXT PRIMARY KEY,
                    status      TEXT NOT NULL,
                    actor       TEXT NOT NULL,
                    note        TEXT,
                    updated_at  TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ix_glossary_status_status
                    ON glossary_status(status);
                """
            )
            await db.commit()

    async def upsert(
        self,
        *,
        term_iri: str,
        status: GlossaryStatus,
        actor: str,
        note: str | None = None,
    ) -> GlossaryStatusRecord:
        now = _now()
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                """
                INSERT INTO glossary_status (term_iri, status, actor, note, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(term_iri) DO UPDATE SET
                    status = excluded.status,
                    actor = excluded.actor,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (term_iri, status.value, actor, note, now),
            )
            await db.commit()
        return GlossaryStatusRecord(
            term_iri=term_iri,
            status=status,
            actor=actor,
            note=note,
            updated_at=now,
        )

    async def get(self, term_iri: str) -> GlossaryStatusRecord | None:
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM glossary_status WHERE term_iri = ?", (term_iri,)
            )
            row = await cur.fetchone()
        return _row(row) if row else None

    async def get_many(
        self, term_iris: list[str]
    ) -> dict[str, GlossaryStatusRecord]:
        if not term_iris:
            return {}
        placeholders = ",".join("?" for _ in term_iris)
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                f"SELECT * FROM glossary_status WHERE term_iri IN ({placeholders})",
                tuple(term_iris),
            )
            rows = await cur.fetchall()
        return {r["term_iri"]: _row(r) for r in rows}

    async def list_all(self) -> list[GlossaryStatusRecord]:
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM glossary_status ORDER BY updated_at DESC"
            )
            rows = await cur.fetchall()
        return [_row(r) for r in rows]

    async def delete(self, term_iri: str) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "DELETE FROM glossary_status WHERE term_iri = ?", (term_iri,)
            )
            await db.commit()


def _row(row: aiosqlite.Row) -> GlossaryStatusRecord:
    return GlossaryStatusRecord(
        term_iri=row["term_iri"],
        status=GlossaryStatus(row["status"]),
        actor=row["actor"],
        note=row["note"],
        updated_at=row["updated_at"],
    )
