"""Data Products catalog + proposal-review routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.rbac import Identity, Role, current_identity, require_role
from app.catalog.models import CatalogProductStatus, CatalogProposalStatus
from app.catalog.service import CatalogService

router = APIRouter(tags=["catalog"])


def _svc(request: Request) -> CatalogService:
    svc = getattr(request.app.state, "catalog_service", None)
    if svc is None:
        raise HTTPException(
            status_code=500, detail={"message": "catalog service not initialized"}
        )
    return svc


class ProductCreate(BaseModel):
    project_id: int = Field(alias="projectId")
    slug: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    owner_actor: str = Field(alias="ownerActor")
    sla: str | None = None
    classes: list[str] = Field(default_factory=list)
    shapes: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    datasource_ids: list[int] = Field(default_factory=list, alias="datasourceIds")
    tags: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class ProductUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    owner_actor: str | None = Field(default=None, alias="ownerActor")
    sla: str | None = None
    classes: list[str] | None = None
    shapes: list[str] | None = None
    queries: list[str] | None = None
    datasource_ids: list[int] | None = Field(default=None, alias="datasourceIds")
    tags: list[str] | None = None

    model_config = {"populate_by_name": True}


class ProposalCreate(BaseModel):
    project_id: int | None = Field(default=None, alias="projectId")
    target_ontology: str = Field(alias="targetOntology", min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    summary: str = ""
    diff: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class ProposalReview(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


# ---------- catalog products ----------


@router.get("/catalog/products", response_model=None)
async def list_products(
    request: Request,
    project_id: int | None = Query(default=None, alias="projectId"),
    status: CatalogProductStatus | None = None,
    _: Identity = Depends(current_identity),
) -> list[dict[str, Any]]:
    products = await _svc(request).list_products(
        project_id=project_id, status=status
    )
    return [p.to_dict() for p in products]


@router.get("/catalog/products/{product_id}", response_model=None)
async def get_product(
    request: Request,
    product_id: int,
    _: Identity = Depends(current_identity),
) -> dict[str, Any]:
    product = await _svc(request).get_product(product_id)
    if product is None:
        raise HTTPException(404, {"message": "product not found"})
    return product.to_dict()


@router.post("/catalog/products", response_model=None)
async def create_product(
    request: Request,
    payload: ProductCreate,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, Any]:
    product = await _svc(request).create_product(
        project_id=payload.project_id,
        slug=payload.slug,
        name=payload.name,
        description=payload.description,
        owner_actor=payload.owner_actor,
        sla=payload.sla,
        classes=payload.classes,
        shapes=payload.shapes,
        queries=payload.queries,
        datasource_ids=payload.datasource_ids,
        tags=payload.tags,
        actor=identity.actor,
        role=identity.role.value,
    )
    return product.to_dict()


@router.patch("/catalog/products/{product_id}", response_model=None)
async def update_product(
    request: Request,
    product_id: int,
    payload: ProductUpdate,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, Any]:
    product = await _svc(request).update_product(
        product_id,
        actor=identity.actor,
        role=identity.role.value,
        **payload.model_dump(exclude_unset=True, by_alias=False),
    )
    if product is None:
        raise HTTPException(404, {"message": "product not found"})
    return product.to_dict()


@router.post("/catalog/products/{product_id}/publish", response_model=None)
async def publish_product(
    request: Request,
    product_id: int,
    identity: Identity = Depends(require_role(Role.STEWARD)),
) -> dict[str, Any]:
    product = await _svc(request).publish_product(
        product_id, actor=identity.actor, role=identity.role.value
    )
    if product is None:
        raise HTTPException(404, {"message": "product not found"})
    return product.to_dict()


@router.post("/catalog/products/{product_id}/retire", response_model=None)
async def retire_product(
    request: Request,
    product_id: int,
    identity: Identity = Depends(require_role(Role.STEWARD)),
) -> dict[str, Any]:
    product = await _svc(request).retire_product(
        product_id, actor=identity.actor, role=identity.role.value
    )
    if product is None:
        raise HTTPException(404, {"message": "product not found"})
    return product.to_dict()


@router.delete("/catalog/products/{product_id}")
async def delete_product(
    request: Request,
    product_id: int,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, str]:
    await _svc(request).delete_product(
        product_id, actor=identity.actor, role=identity.role.value
    )
    return {"status": "ok"}


# ---------- proposals ----------


@router.get("/catalog/proposals", response_model=None)
async def list_proposals(
    request: Request,
    target_ontology: str | None = Query(default=None, alias="targetOntology"),
    status: CatalogProposalStatus | None = None,
    project_id: int | None = Query(default=None, alias="projectId"),
    _: Identity = Depends(current_identity),
) -> list[dict[str, Any]]:
    proposals = await _svc(request).list_proposals(
        target_ontology=target_ontology, status=status, project_id=project_id
    )
    return [p.to_dict() for p in proposals]


@router.get("/catalog/proposals/{proposal_id}", response_model=None)
async def get_proposal(
    request: Request,
    proposal_id: int,
    _: Identity = Depends(current_identity),
) -> dict[str, Any]:
    proposal = await _svc(request).get_proposal(proposal_id)
    if proposal is None:
        raise HTTPException(404, {"message": "proposal not found"})
    return proposal.to_dict()


@router.post("/catalog/proposals", response_model=None)
async def create_proposal(
    request: Request,
    payload: ProposalCreate,
    identity: Identity = Depends(current_identity),
) -> dict[str, Any]:
    proposal = await _svc(request).create_proposal(
        project_id=payload.project_id,
        target_ontology=payload.target_ontology,
        title=payload.title,
        summary=payload.summary,
        diff=payload.diff,
        author=identity.actor,
        role=identity.role.value,
    )
    return proposal.to_dict()


@router.post("/catalog/proposals/{proposal_id}/approve", response_model=None)
async def approve_proposal(
    request: Request,
    proposal_id: int,
    payload: ProposalReview,
    identity: Identity = Depends(require_role(Role.STEWARD)),
) -> dict[str, Any]:
    proposal = await _svc(request).approve_proposal(
        proposal_id,
        reviewer=identity.actor,
        role=identity.role.value,
        note=payload.note,
    )
    if proposal is None:
        raise HTTPException(404, {"message": "proposal not found"})
    return proposal.to_dict()


@router.post("/catalog/proposals/{proposal_id}/reject", response_model=None)
async def reject_proposal(
    request: Request,
    proposal_id: int,
    payload: ProposalReview,
    identity: Identity = Depends(require_role(Role.STEWARD)),
) -> dict[str, Any]:
    proposal = await _svc(request).reject_proposal(
        proposal_id,
        reviewer=identity.actor,
        role=identity.role.value,
        note=payload.note,
    )
    if proposal is None:
        raise HTTPException(404, {"message": "proposal not found"})
    return proposal.to_dict()


@router.post("/catalog/proposals/{proposal_id}/merge", response_model=None)
async def merge_proposal(
    request: Request,
    proposal_id: int,
    payload: ProposalReview,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, Any]:
    proposal = await _svc(request).mark_merged(
        proposal_id,
        reviewer=identity.actor,
        role=identity.role.value,
        note=payload.note,
    )
    if proposal is None:
        raise HTTPException(404, {"message": "proposal not found"})
    return proposal.to_dict()
