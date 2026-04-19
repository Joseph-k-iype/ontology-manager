"""Dataclasses + enums for the project scoping layer."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any


class ProjectRole(str, Enum):
    ARCHITECT = "project.architect"
    SME = "project.sme"
    STEWARD = "project.steward"
    DEVELOPER = "project.developer"
    VIEWER = "project.viewer"


# Role → allowed global roles that satisfy a project role without explicit
# membership. Keeps dev flows working: a workspace architect can act as a
# project architect anywhere without being enrolled in every project.
from app.auth.rbac import Role

PROJECT_ROLE_GLOBAL_FALLBACK: dict[ProjectRole, frozenset[Role]] = {
    ProjectRole.ARCHITECT: frozenset({Role.ARCHITECT}),
    ProjectRole.SME: frozenset({Role.ARCHITECT, Role.SME}),
    ProjectRole.STEWARD: frozenset({Role.ARCHITECT, Role.STEWARD}),
    ProjectRole.DEVELOPER: frozenset({Role.ARCHITECT, Role.DEVELOPER}),
    ProjectRole.VIEWER: frozenset({Role.ARCHITECT, Role.SME, Role.STEWARD, Role.DEVELOPER, Role.BROWSER}),
}


@dataclass
class Workspace:
    id: int
    slug: str
    name: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "slug": self.slug, "name": self.name, "createdAt": self.created_at}


@dataclass
class Project:
    id: int
    workspace_id: int
    slug: str
    name: str
    description: str | None
    owner_actor: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "workspaceId": self.workspace_id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "ownerActor": self.owner_actor,
            "createdAt": self.created_at,
        }


@dataclass
class Membership:
    id: int
    project_id: int
    actor: str
    role: ProjectRole
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "projectId": self.project_id,
            "actor": self.actor,
            "role": self.role.value,
            "createdAt": self.created_at,
        }


@dataclass
class ProjectOntology:
    id: int
    project_id: int
    ontology_slug: str
    role: str  # "hub" | "spoke" | "reference"
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "projectId": self.project_id,
            "ontologySlug": self.ontology_slug,
            "role": self.role,
            "createdAt": self.created_at,
        }


@dataclass
class System:
    id: int
    project_id: int
    slug: str
    name: str
    kind: str  # "app" | "warehouse" | "lake" | "api"
    description: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "projectId": self.project_id,
            "slug": self.slug,
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
            "createdAt": self.created_at,
        }


@dataclass
class Database:
    id: int
    system_id: int
    slug: str
    name: str
    engine: str  # "postgres" | "snowflake" | "bigquery" | "databricks" | "rest" | "csv" | ...
    description: str | None
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "systemId": self.system_id,
            "slug": self.slug,
            "name": self.name,
            "engine": self.engine,
            "description": self.description,
            "createdAt": self.created_at,
        }


@dataclass
class DataSource:
    id: int
    database_id: int
    slug: str
    conn_uri_secret_ref: str | None
    secret_env_var: str | None
    read_only: bool
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "databaseId": self.database_id,
            "slug": self.slug,
            "connUriSecretRef": self.conn_uri_secret_ref,
            "secretEnvVar": self.secret_env_var,
            "readOnly": self.read_only,
            "createdAt": self.created_at,
        }
