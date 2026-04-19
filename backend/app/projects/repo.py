"""SQLite repository for the project scoping layer.

All business rules (role enum validation, slug format, PROV-O emission)
live in service.py; this module is pure CRUD.
"""

from __future__ import annotations

from pathlib import Path

import aiosqlite

from app.projects.models import (
    Database,
    DataSource,
    Membership,
    Project,
    ProjectOntology,
    ProjectRole,
    System,
    Workspace,
)


class ProjectRepo:
    def __init__(self, sqlite_path: str | Path) -> None:
        self._sqlite_path = str(sqlite_path)

    async def init_schema(self) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute("PRAGMA foreign_keys = ON")
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS workspaces (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug        TEXT NOT NULL UNIQUE,
                    name        TEXT NOT NULL,
                    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS projects (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id  INTEGER NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                    slug          TEXT NOT NULL,
                    name          TEXT NOT NULL,
                    description   TEXT,
                    owner_actor   TEXT NOT NULL,
                    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (workspace_id, slug)
                );
                CREATE INDEX IF NOT EXISTS idx_projects_workspace ON projects(workspace_id);

                CREATE TABLE IF NOT EXISTS project_memberships (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    actor       TEXT NOT NULL,
                    role        TEXT NOT NULL,
                    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (project_id, actor)
                );
                CREATE INDEX IF NOT EXISTS idx_memberships_actor ON project_memberships(actor);

                CREATE TABLE IF NOT EXISTS project_ontologies (
                    id             INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id     INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    ontology_slug  TEXT NOT NULL,
                    role           TEXT NOT NULL,
                    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (project_id, ontology_slug)
                );
                CREATE INDEX IF NOT EXISTS idx_proj_onto_slug ON project_ontologies(ontology_slug);

                CREATE TABLE IF NOT EXISTS systems (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id   INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    slug         TEXT NOT NULL,
                    name         TEXT NOT NULL,
                    kind         TEXT NOT NULL,
                    description  TEXT,
                    created_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (project_id, slug)
                );

                CREATE TABLE IF NOT EXISTS databases (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    system_id    INTEGER NOT NULL REFERENCES systems(id) ON DELETE CASCADE,
                    slug         TEXT NOT NULL,
                    name         TEXT NOT NULL,
                    engine       TEXT NOT NULL,
                    description  TEXT,
                    created_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (system_id, slug)
                );

                CREATE TABLE IF NOT EXISTS datasources (
                    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
                    database_id          INTEGER NOT NULL REFERENCES databases(id) ON DELETE CASCADE,
                    slug                 TEXT NOT NULL,
                    conn_uri_secret_ref  TEXT,
                    secret_env_var       TEXT,
                    read_only            INTEGER NOT NULL DEFAULT 1,
                    created_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (database_id, slug)
                );
                """
            )
            await db.commit()
            # Best-effort: ensure a default workspace exists so single-tenant
            # dev flows don't have to create one first.
            await db.execute(
                "INSERT OR IGNORE INTO workspaces (slug, name) VALUES ('default', 'Default Workspace')"
            )
            await db.commit()

    # ---------- workspaces ----------

    async def list_workspaces(self) -> list[Workspace]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute("SELECT * FROM workspaces ORDER BY slug")).fetchall()
        return [_row_workspace(r) for r in rows]

    async def get_workspace(self, workspace_id: int) -> Workspace | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute("SELECT * FROM workspaces WHERE id = ?", (workspace_id,))
            ).fetchone()
        return _row_workspace(row) if row else None

    async def get_workspace_by_slug(self, slug: str) -> Workspace | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute("SELECT * FROM workspaces WHERE slug = ?", (slug,))
            ).fetchone()
        return _row_workspace(row) if row else None

    async def create_workspace(self, slug: str, name: str) -> Workspace:
        async with aiosqlite.connect(self._sqlite_path) as db:
            cursor = await db.execute(
                "INSERT INTO workspaces (slug, name) VALUES (?, ?)", (slug, name)
            )
            await db.commit()
            wid = cursor.lastrowid
        ws = await self.get_workspace(int(wid))
        assert ws is not None
        return ws

    # ---------- projects ----------

    async def list_projects(self, workspace_id: int | None = None) -> list[Project]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            if workspace_id is None:
                rows = await (await db.execute("SELECT * FROM projects ORDER BY slug")).fetchall()
            else:
                rows = await (
                    await db.execute(
                        "SELECT * FROM projects WHERE workspace_id = ? ORDER BY slug",
                        (workspace_id,),
                    )
                ).fetchall()
        return [_row_project(r) for r in rows]

    async def get_project(self, project_id: int) -> Project | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute("SELECT * FROM projects WHERE id = ?", (project_id,))
            ).fetchone()
        return _row_project(row) if row else None

    async def get_project_by_slug(self, workspace_id: int, slug: str) -> Project | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT * FROM projects WHERE workspace_id = ? AND slug = ?",
                    (workspace_id, slug),
                )
            ).fetchone()
        return _row_project(row) if row else None

    async def create_project(
        self,
        *,
        workspace_id: int,
        slug: str,
        name: str,
        owner_actor: str,
        description: str | None = None,
    ) -> Project:
        async with aiosqlite.connect(self._sqlite_path) as db:
            cursor = await db.execute(
                "INSERT INTO projects (workspace_id, slug, name, description, owner_actor) "
                "VALUES (?, ?, ?, ?, ?)",
                (workspace_id, slug, name, description, owner_actor),
            )
            await db.commit()
            pid = cursor.lastrowid
        p = await self.get_project(int(pid))
        assert p is not None
        return p

    async def delete_project(self, project_id: int) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute("PRAGMA foreign_keys = ON")
            await db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            await db.commit()

    # ---------- memberships ----------

    async def list_memberships(self, project_id: int) -> list[Membership]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM project_memberships WHERE project_id = ? ORDER BY actor",
                    (project_id,),
                )
            ).fetchall()
        return [_row_membership(r) for r in rows]

    async def memberships_for_actor(self, actor: str) -> list[Membership]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM project_memberships WHERE actor = ?", (actor,)
                )
            ).fetchall()
        return [_row_membership(r) for r in rows]

    async def get_membership(self, project_id: int, actor: str) -> Membership | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT * FROM project_memberships WHERE project_id = ? AND actor = ?",
                    (project_id, actor),
                )
            ).fetchone()
        return _row_membership(row) if row else None

    async def upsert_membership(
        self, *, project_id: int, actor: str, role: ProjectRole
    ) -> Membership:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute(
                "INSERT INTO project_memberships (project_id, actor, role) VALUES (?, ?, ?) "
                "ON CONFLICT(project_id, actor) DO UPDATE SET role = excluded.role",
                (project_id, actor, role.value),
            )
            await db.commit()
        m = await self.get_membership(project_id, actor)
        assert m is not None
        return m

    async def remove_membership(self, project_id: int, actor: str) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute(
                "DELETE FROM project_memberships WHERE project_id = ? AND actor = ?",
                (project_id, actor),
            )
            await db.commit()

    # ---------- project_ontologies ----------

    async def list_project_ontologies(self, project_id: int) -> list[ProjectOntology]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM project_ontologies WHERE project_id = ? ORDER BY role, ontology_slug",
                    (project_id,),
                )
            ).fetchall()
        return [_row_project_ontology(r) for r in rows]

    async def list_projects_for_ontology(self, ontology_slug: str) -> list[ProjectOntology]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM project_ontologies WHERE ontology_slug = ? ORDER BY project_id",
                    (ontology_slug,),
                )
            ).fetchall()
        return [_row_project_ontology(r) for r in rows]

    async def attach_ontology(
        self, *, project_id: int, ontology_slug: str, role: str
    ) -> ProjectOntology:
        async with aiosqlite.connect(self._sqlite_path) as db:
            cursor = await db.execute(
                "INSERT INTO project_ontologies (project_id, ontology_slug, role) VALUES (?, ?, ?) "
                "ON CONFLICT(project_id, ontology_slug) DO UPDATE SET role = excluded.role "
                "RETURNING id",
                (project_id, ontology_slug, role),
            )
            row = await cursor.fetchone()
            await db.commit()
            new_id = int(row[0]) if row else 0
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            out = await (
                await db.execute("SELECT * FROM project_ontologies WHERE id = ?", (new_id,))
            ).fetchone()
        assert out is not None
        return _row_project_ontology(out)

    async def detach_ontology(self, *, project_id: int, ontology_slug: str) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute(
                "DELETE FROM project_ontologies WHERE project_id = ? AND ontology_slug = ?",
                (project_id, ontology_slug),
            )
            await db.commit()

    # ---------- systems ----------

    async def list_systems(self, project_id: int) -> list[System]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM systems WHERE project_id = ? ORDER BY slug", (project_id,)
                )
            ).fetchall()
        return [_row_system(r) for r in rows]

    async def get_system(self, system_id: int) -> System | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute("SELECT * FROM systems WHERE id = ?", (system_id,))
            ).fetchone()
        return _row_system(row) if row else None

    async def create_system(
        self,
        *,
        project_id: int,
        slug: str,
        name: str,
        kind: str,
        description: str | None = None,
    ) -> System:
        async with aiosqlite.connect(self._sqlite_path) as db:
            cursor = await db.execute(
                "INSERT INTO systems (project_id, slug, name, kind, description) "
                "VALUES (?, ?, ?, ?, ?)",
                (project_id, slug, name, kind, description),
            )
            await db.commit()
            sid = cursor.lastrowid
        s = await self.get_system(int(sid))
        assert s is not None
        return s

    # ---------- databases ----------

    async def list_databases(self, system_id: int) -> list[Database]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM databases WHERE system_id = ? ORDER BY slug", (system_id,)
                )
            ).fetchall()
        return [_row_database(r) for r in rows]

    async def get_database(self, database_id: int) -> Database | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute("SELECT * FROM databases WHERE id = ?", (database_id,))
            ).fetchone()
        return _row_database(row) if row else None

    async def create_database(
        self,
        *,
        system_id: int,
        slug: str,
        name: str,
        engine: str,
        description: str | None = None,
    ) -> Database:
        async with aiosqlite.connect(self._sqlite_path) as db:
            cursor = await db.execute(
                "INSERT INTO databases (system_id, slug, name, engine, description) "
                "VALUES (?, ?, ?, ?, ?)",
                (system_id, slug, name, engine, description),
            )
            await db.commit()
            did = cursor.lastrowid
        d = await self.get_database(int(did))
        assert d is not None
        return d

    # ---------- datasources ----------

    async def list_datasources(self, database_id: int) -> list[DataSource]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (
                await db.execute(
                    "SELECT * FROM datasources WHERE database_id = ? ORDER BY slug",
                    (database_id,),
                )
            ).fetchall()
        return [_row_datasource(r) for r in rows]

    async def get_datasource(self, datasource_id: int) -> DataSource | None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT * FROM datasources WHERE id = ?", (datasource_id,)
                )
            ).fetchone()
        return _row_datasource(row) if row else None

    async def create_datasource(
        self,
        *,
        database_id: int,
        slug: str,
        conn_uri_secret_ref: str | None,
        secret_env_var: str | None,
        read_only: bool = True,
    ) -> DataSource:
        async with aiosqlite.connect(self._sqlite_path) as db:
            cursor = await db.execute(
                "INSERT INTO datasources (database_id, slug, conn_uri_secret_ref, secret_env_var, read_only) "
                "VALUES (?, ?, ?, ?, ?)",
                (database_id, slug, conn_uri_secret_ref, secret_env_var, 1 if read_only else 0),
            )
            await db.commit()
            dsid = cursor.lastrowid
        ds = await self.get_datasource(int(dsid))
        assert ds is not None
        return ds


# ---------- row decoders ----------


def _row_workspace(row: object) -> Workspace:
    return Workspace(id=row["id"], slug=row["slug"], name=row["name"], created_at=row["created_at"])


def _row_project(row: object) -> Project:
    return Project(
        id=row["id"],
        workspace_id=row["workspace_id"],
        slug=row["slug"],
        name=row["name"],
        description=row["description"],
        owner_actor=row["owner_actor"],
        created_at=row["created_at"],
    )


def _row_membership(row: object) -> Membership:
    return Membership(
        id=row["id"],
        project_id=row["project_id"],
        actor=row["actor"],
        role=ProjectRole(row["role"]),
        created_at=row["created_at"],
    )


def _row_project_ontology(row: object) -> ProjectOntology:
    return ProjectOntology(
        id=row["id"],
        project_id=row["project_id"],
        ontology_slug=row["ontology_slug"],
        role=row["role"],
        created_at=row["created_at"],
    )


def _row_system(row: object) -> System:
    return System(
        id=row["id"],
        project_id=row["project_id"],
        slug=row["slug"],
        name=row["name"],
        kind=row["kind"],
        description=row["description"],
        created_at=row["created_at"],
    )


def _row_database(row: object) -> Database:
    return Database(
        id=row["id"],
        system_id=row["system_id"],
        slug=row["slug"],
        name=row["name"],
        engine=row["engine"],
        description=row["description"],
        created_at=row["created_at"],
    )


def _row_datasource(row: object) -> DataSource:
    return DataSource(
        id=row["id"],
        database_id=row["database_id"],
        slug=row["slug"],
        conn_uri_secret_ref=row["conn_uri_secret_ref"],
        secret_env_var=row["secret_env_var"],
        read_only=bool(row["read_only"]),
        created_at=row["created_at"],
    )
