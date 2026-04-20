"""Executive dashboard route."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth.rbac import Identity, current_identity
from app.dashboard.service import DashboardService

router = APIRouter(tags=["dashboard"])


def _svc(request: Request) -> DashboardService:
    svc = getattr(request.app.state, "dashboard_service", None)
    if svc is None:
        raise HTTPException(
            status_code=500, detail={"message": "dashboard service not initialized"}
        )
    return svc


@router.get("/exec/summary", response_model=None)
async def exec_summary(
    request: Request,
    activity_limit: int = Query(default=25, ge=1, le=200, alias="activityLimit"),
    _: Identity = Depends(current_identity),
) -> dict[str, Any]:
    summary = await _svc(request).summary(activity_limit=activity_limit)
    return summary.to_dict()
