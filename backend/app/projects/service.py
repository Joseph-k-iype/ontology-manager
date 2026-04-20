"""Business logic for the project scoping layer.

Validates slug format + engine/kind enums, emits a PROV-O :Activity on
every mutation, and mediates membership lookups for the RBAC guard.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.core.exceptions import ConflictError, NotFoundError, ValidationFailed
from app.core.logging import get_logger
from app.projects.models import (
    PROJECT_ROLE_GLOBAL_FALLBACK,
    Database,
    DataSource,
    Membership,
    Project,
    ProjectOntology,
    ProjectRole,
    System,
    Workspace,
)
from app.projects.repo import ProjectRepo

log = get_logger(__name__)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
_VALID_SYSTEM_KINDS = frozenset({"app", "warehouse", "lake", "api", "other"})
_VALID_DB_ENGINES = frozenset(
    {"postgres", "mysql", "snowflake", "bigquery", "databricks", "rest", "csv", "sqlite", "other"}
)
_VALID_PROJECT_ONTOLOGY_ROLES = frozenset({"hub", "spoke", "reference"})


def _validate_slug(value: str, field: str = "slug") -> None:
    if not _SLUG_RE.match(value):
        raise ValidationFailed(
            f"Invalid {field} '{value}': must match {_SLUG_RE.pattern}"
        )


class ProjectService:
    def __init__(self, sqlite_path: str | Path) -> None:
        self._repo = ProjectRepo(sqlite_path)
        self._prov: Any = None

    @property
    def repo(self) -> ProjectRepo:
        return self._repo

    def set_prov(self, prov: Any) -> None:
        self._prov = prov

    async def _record_prov(
        self,
        type_: str,
        *,
        project_id: int | None = None,
        datasource_id: int | None = None,
        actor: str = "system",
        role: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        if self._prov is None:
            return
        try:
            await self._prov.record(
                type=type_,
                actor=actor,
                role=role,
                project_id=project_id,
                datasource_id=datasource_id,
                payload=payload,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("prov.record_failed", type=type_, err=str(exc))

    async def init_schema(self) -> None:
        await self._repo.init_schema()

    # ---------- workspaces ----------

    async def list_workspaces(self) -> list[Workspace]:
        return await self._repo.list_workspaces()

    async def get_default_workspace(self) -> Workspace:
        ws = await self._repo.get_workspace_by_slug("default")
        if ws is None:
            ws = await self._repo.create_workspace("default", "Default Workspace")
        return ws

    async def create_workspace(self, slug: str, name: str, actor: str = "system") -> Workspace:
        _validate_slug(slug, field="workspace slug")
        existing = await self._repo.get_workspace_by_slug(slug)
        if existing is not None:
            raise ConflictError(f"Workspace slug already exists: {slug}")
        ws = await self._repo.create_workspace(slug, name)
        await self._record_prov("workspace.create", actor=actor, payload={"slug": slug, "name": name})
        return ws

    # ---------- projects ----------

    async def list_projects(self, workspace_id: int | None = None) -> list[Project]:
        return await self._repo.list_projects(workspace_id)

    async def get_project(self, project_id: int) -> Project:
        p = await self._repo.get_project(project_id)
        if p is None:
            raise NotFoundError(f"Project not found: id={project_id}")
        return p

    async def get_project_by_slug(self, workspace_slug: str, slug: str) -> Project:
        ws = await self._repo.get_workspace_by_slug(workspace_slug)
        if ws is None:
            raise NotFoundError(f"Workspace not found: {workspace_slug}")
        p = await self._repo.get_project_by_slug(ws.id, slug)
        if p is None:
            raise NotFoundError(f"Project not found: {workspace_slug}/{slug}")
        return p

    async def create_project(
        self,
        *,
        slug: str,
        name: str,
        owner_actor: str,
        description: str | None = None,
        workspace_id: int | None = None,
        actor: str = "system",
        role: str | None = None,
    ) -> Project:
        _validate_slug(slug, field="project slug")
        if workspace_id is None:
            ws = await self.get_default_workspace()
            workspace_id = ws.id
        else:
            ws = await self._repo.get_workspace(workspace_id)
            if ws is None:
                raise NotFoundError(f"Workspace not found: id={workspace_id}")
        existing = await self._repo.get_project_by_slug(workspace_id, slug)
        if existing is not None:
            raise ConflictError(f"Project slug already exists in workspace: {slug}")
        project = await self._repo.create_project(
            workspace_id=workspace_id,
            slug=slug,
            name=name,
            owner_actor=owner_actor,
            description=description,
        )
        # Owner is auto-enrolled as project architect.
        await self._repo.upsert_membership(
            project_id=project.id, actor=owner_actor, role=ProjectRole.ARCHITECT
        )
        await self._record_prov(
            "project.create",
            project_id=project.id,
            actor=actor,
            role=role,
            payload={"slug": slug, "name": name, "ownerActor": owner_actor},
        )
        return project

    async def delete_project(
        self, project_id: int, *, actor: str = "system", role: str | None = None
    ) -> None:
        p = await self.get_project(project_id)
        await self._repo.delete_project(project_id)
        await self._record_prov(
            "project.delete",
            project_id=project_id,
            actor=actor,
            role=role,
            payload={"slug": p.slug},
        )

    # ---------- memberships + authorization ----------

    async def list_memberships(self, project_id: int) -> list[Membership]:
        return await self._repo.list_memberships(project_id)

    async def upsert_membership(
        self,
        *,
        project_id: int,
        actor: str,
        role: ProjectRole,
        actor_of_change: str = "system",
        role_of_change: str | None = None,
    ) -> Membership:
        await self.get_project(project_id)
        m = await self._repo.upsert_membership(project_id=project_id, actor=actor, role=role)
        await self._record_prov(
            "project.membership.upsert",
            project_id=project_id,
            actor=actor_of_change,
            role=role_of_change,
            payload={"targetActor": actor, "targetRole": role.value},
        )
        return m

    async def remove_membership(
        self,
        *,
        project_id: int,
        actor: str,
        actor_of_change: str = "system",
        role_of_change: str | None = None,
    ) -> None:
        await self._repo.remove_membership(project_id, actor)
        await self._record_prov(
            "project.membership.remove",
            project_id=project_id,
            actor=actor_of_change,
            role=role_of_change,
            payload={"targetActor": actor},
        )

    async def actor_has_project_role(
        self,
        *,
        actor: str,
        global_role: Any,  # app.auth.rbac.Role
        project_id: int,
        required: ProjectRole,
    ) -> bool:
        """True if the identity satisfies `required` on `project_id`.

        Resolution order: explicit membership → global-role fallback (an
        architect/steward with the right global role is allowed to act
        in any project without an explicit enrollment row).
        """
        from app.auth.rbac import Role

        # Owner is always an architect.
        project = await self._repo.get_project(project_id)
        if project is None:
            return False
        if project.owner_actor == actor:
            return True

        membership = await self._repo.get_membership(project_id, actor)
        if membership is not None:
            # role ranking: architect > steward > sme ≈ developer > viewer
            rank = {
                ProjectRole.ARCHITECT: 5,
                ProjectRole.STEWARD: 4,
                ProjectRole.SME: 3,
                ProjectRole.DEVELOPER: 3,
                ProjectRole.VIEWER: 1,
            }
            return rank.get(membership.role, 0) >= rank.get(required, 999)
        # Global-role fallback (defined in models.PROJECT_ROLE_GLOBAL_FALLBACK).
        allowed_globals = PROJECT_ROLE_GLOBAL_FALLBACK.get(required, frozenset())
        try:
            global_role_enum = global_role if isinstance(global_role, Role) else Role(global_role)
        except ValueError:
            return False
        return global_role_enum in allowed_globals

    # ---------- project ontologies ----------

    async def list_project_ontologies(self, project_id: int) -> list[ProjectOntology]:
        return await self._repo.list_project_ontologies(project_id)

    async def list_projects_for_ontology(self, ontology_slug: str) -> list[ProjectOntology]:
        return await self._repo.list_projects_for_ontology(ontology_slug)

    async def attach_ontology(
        self,
        *,
        project_id: int,
        ontology_slug: str,
        role: str,
        actor: str = "system",
        role_of_change: str | None = None,
    ) -> ProjectOntology:
        await self.get_project(project_id)
        if role not in _VALID_PROJECT_ONTOLOGY_ROLES:
            raise ValidationFailed(
                f"Invalid project ontology role '{role}'. Allowed: {sorted(_VALID_PROJECT_ONTOLOGY_ROLES)}"
            )
        po = await self._repo.attach_ontology(
            project_id=project_id, ontology_slug=ontology_slug, role=role
        )
        await self._record_prov(
            "project.ontology.attach",
            project_id=project_id,
            actor=actor,
            role=role_of_change,
            payload={"ontologySlug": ontology_slug, "role": role},
        )
        return po

    async def detach_ontology(
        self,
        *,
        project_id: int,
        ontology_slug: str,
        actor: str = "system",
        role_of_change: str | None = None,
    ) -> None:
        await self._repo.detach_ontology(project_id=project_id, ontology_slug=ontology_slug)
        await self._record_prov(
            "project.ontology.detach",
            project_id=project_id,
            actor=actor,
            role=role_of_change,
            payload={"ontologySlug": ontology_slug},
        )

    # ---------- systems / databases / datasources ----------

    async def list_systems(self, project_id: int) -> list[System]:
        return await self._repo.list_systems(project_id)

    async def create_system(
        self,
        *,
        project_id: int,
        slug: str,
        name: str,
        kind: str,
        description: str | None = None,
        actor: str = "system",
        role: str | None = None,
    ) -> System:
        await self.get_project(project_id)
        _validate_slug(slug, field="system slug")
        if kind not in _VALID_SYSTEM_KINDS:
            raise ValidationFailed(
                f"Invalid system kind '{kind}'. Allowed: {sorted(_VALID_SYSTEM_KINDS)}"
            )
        system = await self._repo.create_system(
            project_id=project_id, slug=slug, name=name, kind=kind, description=description
        )
        await self._record_prov(
            "project.system.create",
            project_id=project_id,
            actor=actor,
            role=role,
            payload={"slug": slug, "name": name, "kind": kind},
        )
        return system

    async def get_system(self, system_id: int) -> System:
        s = await self._repo.get_system(system_id)
        if s is None:
            raise NotFoundError(f"System not found: id={system_id}")
        return s

    async def list_databases(self, system_id: int) -> list[Database]:
        return await self._repo.list_databases(system_id)

    async def create_database(
        self,
        *,
        system_id: int,
        slug: str,
        name: str,
        engine: str,
        description: str | None = None,
        actor: str = "system",
        role: str | None = None,
    ) -> Database:
        system = await self.get_system(system_id)
        _validate_slug(slug, field="database slug")
        if engine not in _VALID_DB_ENGINES:
            raise ValidationFailed(
                f"Invalid database engine '{engine}'. Allowed: {sorted(_VALID_DB_ENGINES)}"
            )
        db = await self._repo.create_database(
            system_id=system_id, slug=slug, name=name, engine=engine, description=description
        )
        await self._record_prov(
            "project.database.create",
            project_id=system.project_id,
            actor=actor,
            role=role,
            payload={"systemId": system_id, "slug": slug, "engine": engine},
        )
        return db

    async def get_database(self, database_id: int) -> Database:
        d = await self._repo.get_database(database_id)
        if d is None:
            raise NotFoundError(f"Database not found: id={database_id}")
        return d

    async def list_datasources(self, database_id: int) -> list[DataSource]:
        return await self._repo.list_datasources(database_id)

    async def get_datasource(self, datasource_id: int) -> DataSource:
        ds = await self._repo.get_datasource(datasource_id)
        if ds is None:
            raise NotFoundError(f"DataSource not found: id={datasource_id}")
        return ds

    async def project_id_for_datasource(self, datasource_id: int) -> int:
        ds = await self.get_datasource(datasource_id)
        db = await self.get_database(ds.database_id)
        s = await self.get_system(db.system_id)
        return s.project_id

    async def get_datasource_for_project(
        self, *, project_id: int, datasource_id: int
    ) -> DataSource:
        """Raise NotFoundError if the datasource isn't in this project's chain."""
        owner = await self.project_id_for_datasource(datasource_id)
        if owner != project_id:
            raise NotFoundError(
                f"DataSource {datasource_id} does not belong to project {project_id}"
            )
        return await self.get_datasource(datasource_id)

    async def record_activity(
        self,
        *,
        type_: str,
        project_id: int | None = None,
        datasource_id: int | None = None,
        actor: str = "system",
        role: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Public shim for other services to emit PROV activities
        through the same wire that project mutations use."""
        await self._record_prov(
            type_,
            project_id=project_id,
            datasource_id=datasource_id,
            actor=actor,
            role=role,
            payload=payload,
        )

    async def create_datasource(
        self,
        *,
        database_id: int,
        slug: str,
        conn_uri_secret_ref: str | None = None,
        secret_env_var: str | None = None,
        read_only: bool = True,
        actor: str = "system",
        role: str | None = None,
    ) -> DataSource:
        db = await self.get_database(database_id)
        _validate_slug(slug, field="datasource slug")
        system = await self.get_system(db.system_id)
        ds = await self._repo.create_datasource(
            database_id=database_id,
            slug=slug,
            conn_uri_secret_ref=conn_uri_secret_ref,
            secret_env_var=secret_env_var,
            read_only=read_only,
        )
        await self._record_prov(
            "project.datasource.create",
            project_id=system.project_id,
            datasource_id=ds.id,
            actor=actor,
            role=role,
            payload={
                "databaseId": database_id,
                "slug": slug,
                "secretEnvVar": secret_env_var,
                "readOnly": read_only,
            },
        )
        return ds
