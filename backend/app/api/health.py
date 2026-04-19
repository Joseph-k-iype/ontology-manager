from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.deps import FalkorClient, falkor_dep

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz(falkor: FalkorClient = Depends(falkor_dep)) -> dict[str, str]:
    try:
        await falkor.query("system", "RETURN 1")
        return {"status": "ok", "falkordb": "up"}
    except Exception as exc:  # pragma: no cover
        return {"status": "degraded", "falkordb": "down", "error": str(exc)}


@router.get("/readyz")
async def readyz() -> dict[str, str]:
    return {"status": "ok"}
