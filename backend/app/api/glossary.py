"""Business glossary routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.auth.rbac import Identity, Role, current_identity, require_role
from app.glossary.models import GlossaryStatus
from app.glossary.service import GlossaryFilters, GlossaryService

router = APIRouter(tags=["glossary"])


def _svc(request: Request) -> GlossaryService:
    svc = getattr(request.app.state, "glossary_service", None)
    if svc is None:
        raise HTTPException(
            status_code=500, detail={"message": "glossary service not initialized"}
        )
    return svc


class StatusUpdate(BaseModel):
    status: GlossaryStatus
    note: str | None = Field(default=None, max_length=512)


def _filters(
    q: str | None = None,
    status: GlossaryStatus | None = None,
    ontology: str | None = None,
    kind: str | None = None,
) -> GlossaryFilters:
    if kind is not None and kind not in ("class", "concept"):
        raise HTTPException(
            status_code=400, detail={"message": "kind must be 'class' or 'concept'"}
        )
    return GlossaryFilters(q=q, status=status, ontology_slug=ontology, kind=kind)


@router.get("/glossary", response_model=None)
async def list_glossary(
    request: Request,
    q: str | None = Query(default=None, min_length=1, max_length=200),
    status: GlossaryStatus | None = None,
    ontology: str | None = None,
    kind: str | None = None,
    _: Identity = Depends(current_identity),
) -> list[dict[str, Any]]:
    terms = await _svc(request).list_terms(_filters(q, status, ontology, kind))
    return [t.to_dict() for t in terms]


@router.get("/glossary/export.csv", response_class=Response)
async def export_glossary_csv(
    request: Request,
    q: str | None = Query(default=None, min_length=1, max_length=200),
    status: GlossaryStatus | None = None,
    ontology: str | None = None,
    kind: str | None = None,
    _: Identity = Depends(current_identity),
) -> Response:
    csv_text = await _svc(request).export_csv(_filters(q, status, ontology, kind))
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=glossary.csv"},
    )


@router.patch("/glossary/status", response_model=None)
async def update_status(
    request: Request,
    term_iri: str = Query(alias="termIri"),
    payload: StatusUpdate = ...,
    identity: Identity = Depends(require_role(Role.STEWARD)),
) -> dict[str, Any]:
    term = await _svc(request).set_status(
        term_iri=term_iri,
        status=payload.status,
        actor=identity.actor,
        role=identity.role.value,
        note=payload.note,
    )
    if term is None:
        raise HTTPException(
            status_code=404,
            detail={"message": f"term not found in any ontology: {term_iri}"},
        )
    return term.to_dict()
