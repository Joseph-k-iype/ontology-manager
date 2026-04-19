"""Version snapshot + diff routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.auth.rbac import Role, require_role
from app.core.exceptions import DomainError
from app.governance.versions import VersionService

router = APIRouter(prefix="/ontologies/{slug}", tags=["versions"])


class SnapshotBody(BaseModel):
    label: str


def _svc(request: Request) -> VersionService:
    return request.app.state.version_service  # type: ignore[no-any-return]


@router.get("/versions")
async def list_versions(slug: str, request: Request) -> list[dict[str, object]]:
    try:
        return [v.to_dict() for v in await _svc(request).list_versions(slug)]
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )


@router.post(
    "/versions",
    status_code=201,
    dependencies=[Depends(require_role(Role.STEWARD, Role.ARCHITECT))],
)
async def create_snapshot(
    slug: str, body: SnapshotBody, request: Request
) -> dict[str, object]:
    try:
        rec = await _svc(request).snapshot(slug, body.label)
        return rec.to_dict()
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )


@router.get("/versions/{version_id}")
async def get_version(
    slug: str, version_id: int, request: Request
) -> dict[str, str]:
    try:
        ttl = await _svc(request).get_version_ttl(slug, version_id)
        return {"turtle": ttl}
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )


@router.delete(
    "/versions/{version_id}",
    status_code=204,
    dependencies=[Depends(require_role(Role.STEWARD, Role.ARCHITECT))],
)
async def delete_version(
    slug: str, version_id: int, request: Request
) -> Response:
    try:
        await _svc(request).delete_version(slug, version_id)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )


@router.get("/versions/{a_id}/diff/{b_id}")
async def diff_versions(
    slug: str, a_id: int, b_id: int, request: Request
) -> dict[str, object]:
    try:
        return (await _svc(request).diff(slug, a_id, b_id)).to_dict()
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )


@router.get("/versions/{version_id}/diff")
async def diff_against_current(
    slug: str,
    version_id: int,
    request: Request,
    target: str = Query(
        "current",
        description="'current' diffs the snapshot vs. the live graph.",
    ),
) -> dict[str, object]:
    if target != "current":
        raise HTTPException(status_code=400, detail="Only target=current supported")
    try:
        return (
            await _svc(request).diff_against_current(slug, version_id)
        ).to_dict()
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )
