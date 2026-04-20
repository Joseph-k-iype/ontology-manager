"""Class-binding + ingest-run routes.

Every mutation is gated on project.architect; reads require
project.viewer. Ingest is project.steward (they own data quality).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.rbac import Identity, current_identity, require_project_role
from app.bindings.models import BindingMode, PredicateSpec
from app.bindings.service import BindingService
from app.ontology.service import OntologyService
from app.projects.models import ProjectRole
from app.projects.service import ProjectService

router = APIRouter(tags=["bindings"])


def _svc(request: Request) -> BindingService:
    svc = getattr(request.app.state, "binding_service", None)
    if svc is None:
        raise HTTPException(
            status_code=500, detail={"message": "binding service not initialised"}
        )
    return svc


def _ontology_service(request: Request) -> OntologyService:
    return request.app.state.ontology_service


def _project_service(request: Request) -> ProjectService:
    return request.app.state.project_service


class PredicateSpecIn(BaseModel):
    predicate: str
    column: str
    datatype: str | None = None


class BindingCreate(BaseModel):
    class_iri: str = Field(alias="classIri")
    ontology_slug: str = Field(alias="ontologySlug")
    datasource_id: int = Field(alias="datasourceId")
    mode: BindingMode
    table: str
    pk_column: str = Field(alias="pkColumn")
    label_column: str | None = Field(default=None, alias="labelColumn")
    iri_template: str = Field(alias="iriTemplate")
    predicates: list[PredicateSpecIn] = []
    refresh_cron: str | None = Field(default=None, alias="refreshCron")

    class Config:
        populate_by_name = True


class IngestRequest(BaseModel):
    max_rows: int | None = Field(default=None, alias="maxRows")

    class Config:
        populate_by_name = True


@router.get("/projects/{project_id}/bindings")
async def list_bindings(
    project_id: int,
    request: Request,
    _: Identity = Depends(require_project_role(ProjectRole.VIEWER)),
    class_iri: str | None = Query(default=None, alias="classIri"),
) -> list[dict[str, Any]]:
    svc = _svc(request)
    bindings = await svc.list_bindings(project_id=project_id, class_iri=class_iri)
    return [b.to_dict() for b in bindings]


@router.post(
    "/projects/{project_id}/bindings",
    status_code=201,
)
async def create_binding(
    project_id: int,
    payload: BindingCreate,
    request: Request,
    identity: Identity = Depends(current_identity),
    _: Identity = Depends(require_project_role(ProjectRole.ARCHITECT)),
) -> dict[str, Any]:
    svc = _svc(request)
    try:
        binding = await svc.create_binding(
            project_id=project_id,
            ontology_slug=payload.ontology_slug,
            class_iri=payload.class_iri,
            datasource_id=payload.datasource_id,
            mode=payload.mode,
            table=payload.table,
            pk_column=payload.pk_column,
            label_column=payload.label_column,
            iri_template=payload.iri_template,
            predicates=[
                PredicateSpec(
                    predicate=p.predicate, column=p.column, datatype=p.datatype
                )
                for p in payload.predicates
            ],
            refresh_cron=payload.refresh_cron,
            actor=identity.actor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)})
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"message": str(exc)})
    return binding.to_dict()


@router.delete(
    "/bindings/{binding_id}",
    status_code=204,
)
async def delete_binding(
    binding_id: int,
    request: Request,
    identity: Identity = Depends(current_identity),
) -> None:
    svc = _svc(request)
    binding = await svc.get_binding(binding_id)
    if binding is None:
        raise HTTPException(status_code=404, detail={"message": "binding not found"})
    proj_svc = _project_service(request)
    allowed = await proj_svc.actor_has_project_role(
        actor=identity.actor,
        project_id=binding.project_id,
        required=ProjectRole.ARCHITECT,
        global_role=identity.role,
    )
    if not allowed:
        raise HTTPException(status_code=403, detail={"message": "project role required"})
    await svc.delete_binding(binding_id, actor=identity.actor)


@router.post("/bindings/{binding_id}/ingest")
async def ingest(
    binding_id: int,
    request: Request,
    payload: IngestRequest | None = None,
    identity: Identity = Depends(current_identity),
) -> dict[str, Any]:
    svc = _svc(request)
    binding = await svc.get_binding(binding_id)
    if binding is None:
        raise HTTPException(status_code=404, detail={"message": "binding not found"})
    proj_svc = _project_service(request)
    allowed = await proj_svc.actor_has_project_role(
        actor=identity.actor,
        project_id=binding.project_id,
        required=ProjectRole.STEWARD,
        global_role=identity.role,
    )
    if not allowed:
        raise HTTPException(
            status_code=403, detail={"message": "project steward role required"}
        )
    ont = await _ontology_service(request).get_by_slug(binding.ontology_slug)
    run = await svc.run_ingest(
        binding_id,
        graph_key=ont.graph_key(),
        actor=identity.actor,
        max_rows=(payload.max_rows if payload else None),
    )
    return run.to_dict()


@router.get("/bindings/{binding_id}/runs")
async def list_runs(
    binding_id: int,
    request: Request,
    identity: Identity = Depends(current_identity),
    limit: int = 20,
) -> list[dict[str, Any]]:
    svc = _svc(request)
    binding = await svc.get_binding(binding_id)
    if binding is None:
        raise HTTPException(status_code=404, detail={"message": "binding not found"})
    proj_svc = _project_service(request)
    allowed = await proj_svc.actor_has_project_role(
        actor=identity.actor,
        project_id=binding.project_id,
        required=ProjectRole.VIEWER,
        global_role=identity.role,
    )
    if not allowed:
        raise HTTPException(
            status_code=403, detail={"message": "project viewer role required"}
        )
    runs = await svc.list_runs(binding_id=binding_id, limit=limit)
    return [r.to_dict() for r in runs]
