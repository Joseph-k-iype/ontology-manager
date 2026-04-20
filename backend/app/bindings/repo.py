"""SQLite persistence for bindings + ingest runs."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from app.bindings.models import (
    Binding,
    BindingMode,
    IngestRun,
    IngestStatus,
    PredicateSpec,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BindingRepo:
    """SQLite-backed store for class bindings and ingest runs.

    Lives next to the projects repo at `data/semantic.db`. Foreign keys
    reference the `projects` + `datasources` tables maintained by
    ProjectRepo, so the repo shares a database.
    """

    def __init__(self, sqlite_path: Path | str) -> None:
        self._path = Path(sqlite_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def init_schema(self) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.execute("PRAGMA foreign_keys = ON;")
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS class_bindings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    ontology_slug TEXT NOT NULL,
                    class_iri TEXT NOT NULL,
                    datasource_id INTEGER NOT NULL,
                    mode TEXT NOT NULL,
                    table_name TEXT NOT NULL,
                    pk_column TEXT NOT NULL,
                    label_column TEXT,
                    iri_template TEXT NOT NULL,
                    predicate_json TEXT NOT NULL DEFAULT '[]',
                    refresh_cron TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (project_id, class_iri, datasource_id, table_name)
                );
                CREATE INDEX IF NOT EXISTS ix_bindings_project
                    ON class_bindings(project_id);
                CREATE INDEX IF NOT EXISTS ix_bindings_class
                    ON class_bindings(class_iri);

                CREATE TABLE IF NOT EXISTS ingest_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    binding_id INTEGER NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    rows_seen INTEGER NOT NULL DEFAULT 0,
                    rows_upserted INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    error TEXT,
                    FOREIGN KEY (binding_id) REFERENCES class_bindings(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS ix_runs_binding
                    ON ingest_runs(binding_id);
                """
            )
            await db.commit()

    # ---------- binding CRUD ----------

    async def create_binding(
        self,
        *,
        project_id: int,
        ontology_slug: str,
        class_iri: str,
        datasource_id: int,
        mode: BindingMode,
        table: str,
        pk_column: str,
        label_column: str | None,
        iri_template: str,
        predicates: list[PredicateSpec],
        refresh_cron: str | None,
    ) -> Binding:
        now = _now()
        predicate_json = json.dumps([p.to_dict() for p in predicates])
        async with aiosqlite.connect(self._path) as db:
            await db.execute("PRAGMA foreign_keys = ON;")
            cur = await db.execute(
                """
                INSERT INTO class_bindings (
                    project_id, ontology_slug, class_iri, datasource_id,
                    mode, table_name, pk_column, label_column, iri_template,
                    predicate_json, refresh_cron, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    ontology_slug,
                    class_iri,
                    datasource_id,
                    mode.value,
                    table,
                    pk_column,
                    label_column,
                    iri_template,
                    predicate_json,
                    refresh_cron,
                    now,
                    now,
                ),
            )
            await db.commit()
            binding_id = cur.lastrowid or 0
        return Binding(
            id=binding_id,
            project_id=project_id,
            ontology_slug=ontology_slug,
            class_iri=class_iri,
            datasource_id=datasource_id,
            mode=mode,
            table=table,
            pk_column=pk_column,
            label_column=label_column,
            iri_template=iri_template,
            predicates=list(predicates),
            refresh_cron=refresh_cron,
            created_at=now,
            updated_at=now,
        )

    async def get_binding(self, binding_id: int) -> Binding | None:
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM class_bindings WHERE id = ?", (binding_id,)
            )
            row = await cur.fetchone()
        return _row_to_binding(row) if row else None

    async def list_bindings(
        self, *, project_id: int | None = None, class_iri: str | None = None
    ) -> list[Binding]:
        q = "SELECT * FROM class_bindings WHERE 1=1"
        args: list[Any] = []
        if project_id is not None:
            q += " AND project_id = ?"
            args.append(project_id)
        if class_iri is not None:
            q += " AND class_iri = ?"
            args.append(class_iri)
        q += " ORDER BY id"
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(q, args)
            rows = await cur.fetchall()
        return [_row_to_binding(r) for r in rows]

    async def delete_binding(self, binding_id: int) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.execute("PRAGMA foreign_keys = ON;")
            await db.execute(
                "DELETE FROM class_bindings WHERE id = ?", (binding_id,)
            )
            await db.commit()

    # ---------- ingest runs ----------

    async def start_run(self, binding_id: int) -> IngestRun:
        now = _now()
        async with aiosqlite.connect(self._path) as db:
            cur = await db.execute(
                """
                INSERT INTO ingest_runs (
                    binding_id, started_at, finished_at,
                    rows_seen, rows_upserted, status, error
                ) VALUES (?, ?, NULL, 0, 0, ?, NULL)
                """,
                (binding_id, now, IngestStatus.RUNNING.value),
            )
            await db.commit()
            run_id = cur.lastrowid or 0
        return IngestRun(
            id=run_id,
            binding_id=binding_id,
            started_at=now,
            finished_at=None,
            rows_seen=0,
            rows_upserted=0,
            status=IngestStatus.RUNNING,
            error=None,
        )

    async def finish_run(
        self,
        run_id: int,
        *,
        rows_seen: int,
        rows_upserted: int,
        status: IngestStatus,
        error: str | None = None,
    ) -> IngestRun:
        now = _now()
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                """
                UPDATE ingest_runs
                   SET finished_at = ?, rows_seen = ?, rows_upserted = ?,
                       status = ?, error = ?
                 WHERE id = ?
                """,
                (
                    now,
                    rows_seen,
                    rows_upserted,
                    status.value,
                    error,
                    run_id,
                ),
            )
            await db.commit()
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM ingest_runs WHERE id = ?", (run_id,)
            )
            row = await cur.fetchone()
        assert row is not None
        return _row_to_run(row)

    async def list_runs(
        self, *, binding_id: int, limit: int = 20
    ) -> list[IngestRun]:
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM ingest_runs WHERE binding_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (binding_id, limit),
            )
            rows = await cur.fetchall()
        return [_row_to_run(r) for r in rows]


def _row_to_binding(row: aiosqlite.Row) -> Binding:
    predicates_raw = json.loads(row["predicate_json"] or "[]")
    predicates = [
        PredicateSpec(
            predicate=p["predicate"],
            column=p["column"],
            datatype=p.get("datatype"),
        )
        for p in predicates_raw
    ]
    return Binding(
        id=row["id"],
        project_id=row["project_id"],
        ontology_slug=row["ontology_slug"],
        class_iri=row["class_iri"],
        datasource_id=row["datasource_id"],
        mode=BindingMode(row["mode"]),
        table=row["table_name"],
        pk_column=row["pk_column"],
        label_column=row["label_column"],
        iri_template=row["iri_template"],
        predicates=predicates,
        refresh_cron=row["refresh_cron"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_run(row: aiosqlite.Row) -> IngestRun:
    return IngestRun(
        id=row["id"],
        binding_id=row["binding_id"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        rows_seen=row["rows_seen"],
        rows_upserted=row["rows_upserted"],
        status=IngestStatus(row["status"]),
        error=row["error"],
    )
