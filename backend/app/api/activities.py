"""PROV-O activity browse routes.

Every mutation in the app records a `:Activity` node in the `prov`
graph. These routes surface that audit trail for steward + architect
dashboards and for compliance export.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.governance.prov import ProvService

router = APIRouter(tags=["audit"])


def _prov(request: Request) -> ProvService:
    return request.app.state.prov_service


@router.get("/ontologies/{slug}/activities", response_model=None)
async def list_ontology_activities(
    request: Request, slug: str, limit: int = Query(100, ge=1, le=1000)
) -> list[dict[str, Any]]:
    rows = await _prov(request).list_for_slug(slug, limit=limit)
    return [r.to_dict() for r in rows]


@router.get("/activities", response_model=None)
async def list_recent_activities(
    request: Request, limit: int = Query(100, ge=1, le=1000)
) -> list[dict[str, Any]]:
    rows = await _prov(request).list_recent(limit=limit)
    return [r.to_dict() for r in rows]
