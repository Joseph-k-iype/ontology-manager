"""Alignment CRUD + suggestions routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.alignment.repo import AlignmentRepo
from app.alignment.suggester import AlignmentSuggester
from app.auth.rbac import Role, require_role
from app.core.exceptions import DomainError
from app.embedding.service import EmbeddingService

router = APIRouter(prefix="/alignments", tags=["alignments"])


class AlignmentCreate(BaseModel):
    sourceSlug: str
    sourceIri: str
    targetSlug: str
    targetIri: str
    kind: str = Field(..., description="equivalentClass|subClassOf|exactMatch|closeMatch|relatedMatch")
    status: str = Field("accepted", description="suggested|accepted|rejected")
    confidence: float = 0.0
    justification: str = ""
    assertedBy: str | None = None


class AlignmentStatusUpdate(BaseModel):
    status: str
    assertedBy: str | None = None


def _repo(request: Request) -> AlignmentRepo:
    return request.app.state.alignment_repo


def _suggester(request: Request) -> AlignmentSuggester:
    return request.app.state.alignment_suggester


def _embedding(request: Request) -> EmbeddingService:
    return request.app.state.embedding_service


@router.get("", response_model=None)
async def list_alignments(
    request: Request,
    source: str | None = Query(None, description="source (spoke) slug"),
    target: str | None = Query(None, description="target (hub) slug"),
    status: str | None = Query(None, description="suggested|accepted|rejected"),
) -> list[dict[str, Any]]:
    try:
        rows = await _repo(request).list_for_pair(
            source_slug=source, target_slug=target, status=status
        )
    except DomainError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    return [r.to_dict() for r in rows]


@router.post(
    "",
    response_model=None,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def create_alignment(request: Request, body: AlignmentCreate) -> dict[str, Any]:
    try:
        alignment = await _repo(request).upsert(
            source_slug=body.sourceSlug,
            source_iri=body.sourceIri,
            target_slug=body.targetSlug,
            target_iri=body.targetIri,
            kind=body.kind,
            status=body.status,
            confidence=body.confidence,
            justification=body.justification,
            asserted_by=body.assertedBy,
        )
    except DomainError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    return alignment.to_dict()


@router.patch(
    "/{alignment_id}/status",
    response_model=None,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def update_alignment_status(
    request: Request, alignment_id: str, body: AlignmentStatusUpdate
) -> dict[str, Any]:
    try:
        alignment = await _repo(request).set_status(
            alignment_id, body.status, asserted_by=body.assertedBy
        )
    except DomainError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    return alignment.to_dict()


@router.delete(
    "/{alignment_id}",
    status_code=204,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def delete_alignment(request: Request, alignment_id: str) -> None:
    await _repo(request).delete(alignment_id)


@router.get("/suggestions", response_model=None)
async def suggestions(
    request: Request,
    source: str = Query(..., description="source (spoke) slug"),
    target: str = Query(..., description="target (hub) slug"),
    sourceIri: str | None = Query(None, description="if set, suggest for just this source class"),
    topK: int = Query(10, ge=1, le=50),
    shortlistK: int = Query(20, ge=1, le=100),
    classLimit: int = Query(50, ge=1, le=500),
) -> dict[str, Any]:
    suggester = _suggester(request)
    try:
        if sourceIri:
            row = await suggester.suggest_for_class(
                source_slug=source,
                target_slug=target,
                source_iri=sourceIri,
                shortlist_k=shortlistK,
                top_k=topK,
            )
            return {"items": [row.to_dict()]}
        rows = await suggester.suggest_for_spoke(
            source_slug=source,
            target_slug=target,
            limit=classLimit,
            shortlist_k=shortlistK,
            top_k=topK,
        )
    except DomainError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    return {"items": [r.to_dict() for r in rows]}


class EmbedBody(BaseModel):
    slug: str


@router.post(
    "/embed",
    response_model=None,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def embed_classes(request: Request, body: EmbedBody) -> dict[str, Any]:
    try:
        report = await _embedding(request).embed_classes(body.slug)
    except DomainError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc)}) from exc
    return report.to_dict()
