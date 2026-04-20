"""Data lineage routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth.rbac import Identity, current_identity
from app.lineage.service import LineageService

router = APIRouter(tags=["lineage"])


def _svc(request: Request) -> LineageService:
    svc = getattr(request.app.state, "lineage_service", None)
    if svc is None:
        raise HTTPException(
            status_code=500, detail={"message": "lineage service not initialized"}
        )
    return svc


@router.get("/lineage/individual", response_model=None)
async def individual_lineage(
    request: Request,
    ontology: str = Query(min_length=1, max_length=80),
    iri: str = Query(min_length=1, max_length=500),
    _: Identity = Depends(current_identity),
) -> dict[str, Any]:
    report = await _svc(request).for_individual(
        ontology_slug=ontology, individual_iri=iri
    )
    return report.to_dict()
