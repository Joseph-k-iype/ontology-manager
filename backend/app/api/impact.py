"""Change-impact analysis routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth.rbac import Identity, current_identity
from app.impact.service import ImpactService

router = APIRouter(tags=["impact"])


def _svc(request: Request) -> ImpactService:
    svc = getattr(request.app.state, "impact_service", None)
    if svc is None:
        raise HTTPException(
            status_code=500, detail={"message": "impact service not initialized"}
        )
    return svc


@router.get("/impact/class", response_model=None)
async def analyze_class(
    request: Request,
    ontology: str = Query(min_length=1, max_length=200),
    iri: str = Query(min_length=1, max_length=512),
    detail_limit: int = Query(default=25, ge=1, le=200, alias="detailLimit"),
    _: Identity = Depends(current_identity),
) -> dict[str, Any]:
    report = await _svc(request).analyze(
        ontology_slug=ontology, class_iri=iri, detail_limit=detail_limit
    )
    return report.to_dict()
