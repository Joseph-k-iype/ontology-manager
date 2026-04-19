"""SHACL shapes + validation routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app.auth.rbac import Role, require_role
from app.core.exceptions import DomainError
from app.shacl.service import ShaclService

router = APIRouter(prefix="/ontologies/{slug}", tags=["shacl"])


class ShapesBody(BaseModel):
    turtle: str


class ValidateBody(BaseModel):
    # Optional ad-hoc shapes override for "try before saving" validation.
    turtle: str | None = None


def _shacl(request: Request) -> ShaclService:
    svc: ShaclService = request.app.state.shacl_service
    return svc


@router.get("/shapes")
async def get_shapes(slug: str, request: Request) -> dict[str, str]:
    try:
        ttl = await _shacl(request).get_shapes(slug)
        return {"turtle": ttl}
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.put(
    "/shapes",
    status_code=204,
    dependencies=[Depends(require_role(Role.STEWARD, Role.ARCHITECT))],
)
async def put_shapes(slug: str, body: ShapesBody, request: Request) -> Response:
    try:
        await _shacl(request).set_shapes(slug, body.turtle)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.delete(
    "/shapes",
    status_code=204,
    dependencies=[Depends(require_role(Role.STEWARD, Role.ARCHITECT))],
)
async def delete_shapes(slug: str, request: Request) -> Response:
    try:
        await _shacl(request).delete_shapes(slug)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.post("/validate")
async def validate(
    slug: str, request: Request, body: ValidateBody = Body(default=ValidateBody())
) -> dict[str, Any]:
    try:
        report = await _shacl(request).validate(slug, shapes_ttl=body.turtle)
        return report.to_dict()
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})
