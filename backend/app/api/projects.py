"""Project / System / Database / DataSource routes (v2 scoping layer)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth.rbac import Identity, Role, current_identity, require_project_role, require_role
from app.projects.models import ProjectRole
from app.projects.service import ProjectService

router = APIRouter(tags=["projects"])


def _svc(request: Request) -> ProjectService:
    svc = getattr(request.app.state, "project_service", None)
    if svc is None:
        raise HTTPException(status_code=500, detail={"message": "project service not initialized"})
    return svc


# ---------- schemas ----------


class ProjectCreate(BaseModel):
    slug: str
    name: str
    description: str | None = None
    workspace_id: int | None = Field(default=None, alias="workspaceId")

    class Config:
        populate_by_name = True


class MembershipUpsert(BaseModel):
    actor: str
    role: ProjectRole


class ProjectOntologyAttach(BaseModel):
    ontology_slug: str = Field(alias="ontologySlug")
    role: str  # "hub" | "spoke" | "reference"

    class Config:
        populate_by_name = True


class SystemCreate(BaseModel):
    slug: str
    name: str
    kind: str  # "app" | "warehouse" | "lake" | "api" | "other"
    description: str | None = None


class DatabaseCreate(BaseModel):
    slug: str
    name: str
    engine: str
    description: str | None = None


class DataSourceCreate(BaseModel):
    slug: str
    conn_uri_secret_ref: str | None = Field(default=None, alias="connUriSecretRef")
    secret_env_var: str | None = Field(default=None, alias="secretEnvVar")
    read_only: bool = Field(default=True, alias="readOnly")

    class Config:
        populate_by_name = True


# ---------- workspaces ----------


@router.get("/workspaces", response_model=None)
async def list_workspaces(request: Request) -> list[dict[str, Any]]:
    return [w.to_dict() for w in await _svc(request).list_workspaces()]


# ---------- projects ----------


@router.get("/projects", response_model=None)
async def list_projects(
    request: Request, workspace_id: int | None = None
) -> list[dict[str, Any]]:
    return [p.to_dict() for p in await _svc(request).list_projects(workspace_id=workspace_id)]


@router.post("/projects", response_model=None)
async def create_project(
    request: Request,
    payload: ProjectCreate,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, Any]:
    project = await _svc(request).create_project(
        slug=payload.slug,
        name=payload.name,
        owner_actor=identity.actor,
        description=payload.description,
        workspace_id=payload.workspace_id,
        actor=identity.actor,
        role=identity.role.value,
    )
    return project.to_dict()


@router.get("/projects/{project_id}", response_model=None)
async def get_project(
    request: Request,
    project_id: int,
    _: Identity = Depends(require_project_role(ProjectRole.VIEWER)),
) -> dict[str, Any]:
    return (await _svc(request).get_project(project_id)).to_dict()


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(
    request: Request,
    project_id: int,
    identity: Identity = Depends(require_project_role(ProjectRole.ARCHITECT)),
) -> None:
    await _svc(request).delete_project(
        project_id, actor=identity.actor, role=identity.role.value
    )


# ---------- project ontologies ----------


@router.get("/projects/{project_id}/ontologies", response_model=None)
async def list_project_ontologies(
    request: Request,
    project_id: int,
    _: Identity = Depends(require_project_role(ProjectRole.VIEWER)),
) -> list[dict[str, Any]]:
    return [po.to_dict() for po in await _svc(request).list_project_ontologies(project_id)]


@router.post("/projects/{project_id}/ontologies", response_model=None)
async def attach_ontology(
    request: Request,
    project_id: int,
    payload: ProjectOntologyAttach,
    identity: Identity = Depends(require_project_role(ProjectRole.ARCHITECT)),
) -> dict[str, Any]:
    po = await _svc(request).attach_ontology(
        project_id=project_id,
        ontology_slug=payload.ontology_slug,
        role=payload.role,
        actor=identity.actor,
        role_of_change=identity.role.value,
    )
    return po.to_dict()


@router.delete("/projects/{project_id}/ontologies/{ontology_slug}", status_code=204)
async def detach_ontology(
    request: Request,
    project_id: int,
    ontology_slug: str,
    identity: Identity = Depends(require_project_role(ProjectRole.ARCHITECT)),
) -> None:
    await _svc(request).detach_ontology(
        project_id=project_id,
        ontology_slug=ontology_slug,
        actor=identity.actor,
        role_of_change=identity.role.value,
    )


# ---------- memberships ----------


@router.get("/projects/{project_id}/members", response_model=None)
async def list_members(
    request: Request,
    project_id: int,
    _: Identity = Depends(require_project_role(ProjectRole.VIEWER)),
) -> list[dict[str, Any]]:
    return [m.to_dict() for m in await _svc(request).list_memberships(project_id)]


@router.post("/projects/{project_id}/members", response_model=None)
async def upsert_member(
    request: Request,
    project_id: int,
    payload: MembershipUpsert,
    identity: Identity = Depends(require_project_role(ProjectRole.ARCHITECT)),
) -> dict[str, Any]:
    m = await _svc(request).upsert_membership(
        project_id=project_id,
        actor=payload.actor,
        role=payload.role,
        actor_of_change=identity.actor,
        role_of_change=identity.role.value,
    )
    return m.to_dict()


@router.delete("/projects/{project_id}/members/{actor}", status_code=204)
async def remove_member(
    request: Request,
    project_id: int,
    actor: str,
    identity: Identity = Depends(require_project_role(ProjectRole.ARCHITECT)),
) -> None:
    await _svc(request).remove_membership(
        project_id=project_id,
        actor=actor,
        actor_of_change=identity.actor,
        role_of_change=identity.role.value,
    )


# ---------- systems / databases / datasources ----------


@router.get("/projects/{project_id}/systems", response_model=None)
async def list_systems(
    request: Request,
    project_id: int,
    _: Identity = Depends(require_project_role(ProjectRole.VIEWER)),
) -> list[dict[str, Any]]:
    return [s.to_dict() for s in await _svc(request).list_systems(project_id)]


@router.post("/projects/{project_id}/systems", response_model=None)
async def create_system(
    request: Request,
    project_id: int,
    payload: SystemCreate,
    identity: Identity = Depends(require_project_role(ProjectRole.ARCHITECT)),
) -> dict[str, Any]:
    s = await _svc(request).create_system(
        project_id=project_id,
        slug=payload.slug,
        name=payload.name,
        kind=payload.kind,
        description=payload.description,
        actor=identity.actor,
        role=identity.role.value,
    )
    return s.to_dict()


@router.get("/systems/{system_id}/databases", response_model=None)
async def list_databases(
    request: Request,
    system_id: int,
    _: Identity = Depends(current_identity),
) -> list[dict[str, Any]]:
    return [d.to_dict() for d in await _svc(request).list_databases(system_id)]


@router.post("/systems/{system_id}/databases", response_model=None)
async def create_database(
    request: Request,
    system_id: int,
    payload: DatabaseCreate,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, Any]:
    # Architect-gate via global role; per-project enforcement on the parent project.
    svc = _svc(request)
    system = await svc.get_system(system_id)
    ok = await svc.actor_has_project_role(
        actor=identity.actor,
        global_role=identity.role,
        project_id=system.project_id,
        required=ProjectRole.ARCHITECT,
    )
    if not ok:
        raise HTTPException(status_code=403, detail={"message": "project architect role required"})
    d = await svc.create_database(
        system_id=system_id,
        slug=payload.slug,
        name=payload.name,
        engine=payload.engine,
        description=payload.description,
        actor=identity.actor,
        role=identity.role.value,
    )
    return d.to_dict()


@router.get("/databases/{database_id}/datasources", response_model=None)
async def list_datasources(
    request: Request,
    database_id: int,
    _: Identity = Depends(current_identity),
) -> list[dict[str, Any]]:
    return [d.to_dict() for d in await _svc(request).list_datasources(database_id)]


@router.post("/databases/{database_id}/datasources", response_model=None)
async def create_datasource(
    request: Request,
    database_id: int,
    payload: DataSourceCreate,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, Any]:
    svc = _svc(request)
    db = await svc.get_database(database_id)
    system = await svc.get_system(db.system_id)
    ok = await svc.actor_has_project_role(
        actor=identity.actor,
        global_role=identity.role,
        project_id=system.project_id,
        required=ProjectRole.ARCHITECT,
    )
    if not ok:
        raise HTTPException(status_code=403, detail={"message": "project architect role required"})
    ds = await svc.create_datasource(
        database_id=database_id,
        slug=payload.slug,
        conn_uri_secret_ref=payload.conn_uri_secret_ref,
        secret_env_var=payload.secret_env_var,
        read_only=payload.read_only,
        actor=identity.actor,
        role=identity.role.value,
    )
    return ds.to_dict()


# ---------- project-scoped activities ----------


@router.get("/projects/{project_id}/activities", response_model=None)
async def list_project_activities(
    request: Request,
    project_id: int,
    limit: int = 100,
    _: Identity = Depends(require_project_role(ProjectRole.VIEWER)),
) -> list[dict[str, Any]]:
    prov = request.app.state.prov_service
    rows = await prov.list_for_project(project_id, limit=limit)
    return [r.to_dict() for r in rows]
