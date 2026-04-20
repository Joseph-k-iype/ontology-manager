"""Workspace-wide search for the ⌘K command palette."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from app.search.palette import PaletteService

router = APIRouter(tags=["search"])


def _svc(request: Request) -> PaletteService:
    svc = getattr(request.app.state, "palette_service", None)
    if svc is None:
        raise HTTPException(
            status_code=500, detail={"message": "palette service not initialised"}
        )
    return svc


@router.get("/search/palette")
async def palette(
    request: Request,
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[dict[str, Any]]:
    hits = await _svc(request).search(q, limit=limit)
    return [h.to_dict() for h in hits]
