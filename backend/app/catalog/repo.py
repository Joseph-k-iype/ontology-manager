"""SQLite persistence for the catalog + proposal workflow."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from app.catalog.models import (
    CatalogProduct,
    CatalogProductStatus,
    CatalogProposal,
    CatalogProposalStatus,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json_list(raw: Any) -> list[Any]:
    if raw in (None, ""):
        return []
    if isinstance(raw, (list, tuple)):
        return list(raw)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def _json_obj(raw: Any) -> dict[str, Any]:
    if raw in (None, ""):
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _product_row(row: aiosqlite.Row) -> CatalogProduct:
    return CatalogProduct(
        id=row["id"],
        project_id=row["project_id"],
        slug=row["slug"],
        name=row["name"],
        description=row["description"],
        owner_actor=row["owner_actor"],
        sla=row["sla"],
        status=CatalogProductStatus(row["status"]),
        classes=_json_list(row["classes_json"]),
        shapes=_json_list(row["shapes_json"]),
        queries=_json_list(row["queries_json"]),
        datasource_ids=_json_list(row["datasources_json"]),
        tags=_json_list(row["tags_json"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _proposal_row(row: aiosqlite.Row) -> CatalogProposal:
    return CatalogProposal(
        id=row["id"],
        project_id=row["project_id"],
        target_ontology=row["target_ontology"],
        title=row["title"],
        summary=row["summary"],
        diff_json=_json_obj(row["diff_json"]),
        author=row["author"],
        status=CatalogProposalStatus(row["status"]),
        reviewer=row["reviewer"],
        review_note=row["review_note"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class CatalogRepo:
    """SQLite-backed store for catalog products + ontology change proposals.

    Shares `data/semantic.db` with the other repos — `project_id` FKs into
    the existing `projects` table. We do not enforce FK constraints on
    datasource_ids (stored as JSON) because nullable-like flexibility is
    more valuable than referential integrity for a bag-of-refs column.
    """

    def __init__(self, sqlite_path: str | Path) -> None:
        self._path = Path(sqlite_path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    async def init_schema(self) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.execute("PRAGMA foreign_keys = ON")
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS catalog_products (
                    id               INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id       INTEGER NOT NULL,
                    slug             TEXT NOT NULL,
                    name             TEXT NOT NULL,
                    description      TEXT,
                    owner_actor      TEXT NOT NULL,
                    sla              TEXT,
                    status           TEXT NOT NULL DEFAULT 'draft',
                    classes_json     TEXT NOT NULL DEFAULT '[]',
                    shapes_json      TEXT NOT NULL DEFAULT '[]',
                    queries_json     TEXT NOT NULL DEFAULT '[]',
                    datasources_json TEXT NOT NULL DEFAULT '[]',
                    tags_json        TEXT NOT NULL DEFAULT '[]',
                    created_at       TEXT NOT NULL,
                    updated_at       TEXT NOT NULL,
                    UNIQUE (project_id, slug)
                );
                CREATE INDEX IF NOT EXISTS ix_catalog_project
                    ON catalog_products(project_id);
                CREATE INDEX IF NOT EXISTS ix_catalog_status
                    ON catalog_products(status);

                CREATE TABLE IF NOT EXISTS catalog_proposals (
                    id               INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id       INTEGER,
                    target_ontology  TEXT NOT NULL,
                    title            TEXT NOT NULL,
                    summary          TEXT NOT NULL DEFAULT '',
                    diff_json        TEXT NOT NULL DEFAULT '{}',
                    author           TEXT NOT NULL,
                    status           TEXT NOT NULL DEFAULT 'open',
                    reviewer         TEXT,
                    review_note      TEXT,
                    created_at       TEXT NOT NULL,
                    updated_at       TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ix_proposals_ontology
                    ON catalog_proposals(target_ontology);
                CREATE INDEX IF NOT EXISTS ix_proposals_status
                    ON catalog_proposals(status);
                """
            )
            await db.commit()

    # ---------- products ----------

    async def create_product(
        self,
        *,
        project_id: int,
        slug: str,
        name: str,
        description: str | None,
        owner_actor: str,
        sla: str | None,
        classes: list[str] | None = None,
        shapes: list[str] | None = None,
        queries: list[str] | None = None,
        datasource_ids: list[int] | None = None,
        tags: list[str] | None = None,
        status: CatalogProductStatus = CatalogProductStatus.DRAFT,
    ) -> CatalogProduct:
        now = _now()
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """
                INSERT INTO catalog_products (
                    project_id, slug, name, description, owner_actor, sla,
                    status, classes_json, shapes_json, queries_json,
                    datasources_json, tags_json, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    project_id,
                    slug,
                    name,
                    description,
                    owner_actor,
                    sla,
                    status.value,
                    json.dumps(classes or []),
                    json.dumps(shapes or []),
                    json.dumps(queries or []),
                    json.dumps(datasource_ids or []),
                    json.dumps(tags or []),
                    now,
                    now,
                ),
            )
            await db.commit()
            row = await (
                await db.execute(
                    "SELECT * FROM catalog_products WHERE id = ?", (cur.lastrowid,)
                )
            ).fetchone()
        assert row is not None
        return _product_row(row)

    async def update_product(
        self,
        product_id: int,
        *,
        name: str | None = None,
        description: str | None = None,
        owner_actor: str | None = None,
        sla: str | None = None,
        status: CatalogProductStatus | None = None,
        classes: list[str] | None = None,
        shapes: list[str] | None = None,
        queries: list[str] | None = None,
        datasource_ids: list[int] | None = None,
        tags: list[str] | None = None,
    ) -> CatalogProduct | None:
        cols: list[str] = []
        args: list[Any] = []
        if name is not None:
            cols.append("name = ?"); args.append(name)
        if description is not None:
            cols.append("description = ?"); args.append(description)
        if owner_actor is not None:
            cols.append("owner_actor = ?"); args.append(owner_actor)
        if sla is not None:
            cols.append("sla = ?"); args.append(sla)
        if status is not None:
            cols.append("status = ?"); args.append(status.value)
        if classes is not None:
            cols.append("classes_json = ?"); args.append(json.dumps(classes))
        if shapes is not None:
            cols.append("shapes_json = ?"); args.append(json.dumps(shapes))
        if queries is not None:
            cols.append("queries_json = ?"); args.append(json.dumps(queries))
        if datasource_ids is not None:
            cols.append("datasources_json = ?"); args.append(json.dumps(datasource_ids))
        if tags is not None:
            cols.append("tags_json = ?"); args.append(json.dumps(tags))
        if not cols:
            return await self.get_product(product_id)
        cols.append("updated_at = ?"); args.append(_now())
        args.append(product_id)
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                f"UPDATE catalog_products SET {', '.join(cols)} WHERE id = ?",
                args,
            )
            await db.commit()
        return await self.get_product(product_id)

    async def get_product(self, product_id: int) -> CatalogProduct | None:
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT * FROM catalog_products WHERE id = ?", (product_id,)
                )
            ).fetchone()
        return _product_row(row) if row else None

    async def list_products(
        self,
        *,
        project_id: int | None = None,
        status: CatalogProductStatus | None = None,
    ) -> list[CatalogProduct]:
        where: list[str] = []
        args: list[Any] = []
        if project_id is not None:
            where.append("project_id = ?"); args.append(project_id)
        if status is not None:
            where.append("status = ?"); args.append(status.value)
        sql = "SELECT * FROM catalog_products"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY updated_at DESC"
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(sql, args)).fetchall()
        return [_product_row(r) for r in rows]

    async def delete_product(self, product_id: int) -> None:
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "DELETE FROM catalog_products WHERE id = ?", (product_id,)
            )
            await db.commit()

    # ---------- proposals ----------

    async def create_proposal(
        self,
        *,
        project_id: int | None,
        target_ontology: str,
        title: str,
        summary: str,
        diff: dict[str, Any],
        author: str,
    ) -> CatalogProposal:
        now = _now()
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """
                INSERT INTO catalog_proposals (
                    project_id, target_ontology, title, summary, diff_json,
                    author, status, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    project_id,
                    target_ontology,
                    title,
                    summary,
                    json.dumps(diff or {}),
                    author,
                    CatalogProposalStatus.OPEN.value,
                    now,
                    now,
                ),
            )
            await db.commit()
            row = await (
                await db.execute(
                    "SELECT * FROM catalog_proposals WHERE id = ?",
                    (cur.lastrowid,),
                )
            ).fetchone()
        assert row is not None
        return _proposal_row(row)

    async def update_proposal_status(
        self,
        proposal_id: int,
        *,
        status: CatalogProposalStatus,
        reviewer: str | None = None,
        review_note: str | None = None,
    ) -> CatalogProposal | None:
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """
                UPDATE catalog_proposals
                SET status = ?, reviewer = ?, review_note = ?, updated_at = ?
                WHERE id = ?
                """,
                (status.value, reviewer, review_note, _now(), proposal_id),
            )
            await db.commit()
        return await self.get_proposal(proposal_id)

    async def get_proposal(self, proposal_id: int) -> CatalogProposal | None:
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT * FROM catalog_proposals WHERE id = ?", (proposal_id,)
                )
            ).fetchone()
        return _proposal_row(row) if row else None

    async def list_proposals(
        self,
        *,
        target_ontology: str | None = None,
        status: CatalogProposalStatus | None = None,
        project_id: int | None = None,
    ) -> list[CatalogProposal]:
        where: list[str] = []
        args: list[Any] = []
        if target_ontology:
            where.append("target_ontology = ?"); args.append(target_ontology)
        if status:
            where.append("status = ?"); args.append(status.value)
        if project_id is not None:
            where.append("project_id = ?"); args.append(project_id)
        sql = "SELECT * FROM catalog_proposals"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY updated_at DESC"
        async with aiosqlite.connect(self._path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute(sql, args)).fetchall()
        return [_proposal_row(r) for r in rows]
