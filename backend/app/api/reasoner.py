"""Reasoner routes — on-demand OWL-RL materialization."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth.rbac import Role, require_role
from app.core.exceptions import DomainError
from app.reasoner import Materializer

router = APIRouter(prefix="/ontologies/{slug}", tags=["reasoner"])


def _materializer(request: Request) -> Materializer:
    return request.app.state.materializer  # type: ignore[no-any-return]


@router.post(
    "/reason",
    dependencies=[Depends(require_role(Role.ARCHITECT, Role.STEWARD))],
)
async def reason(slug: str, request: Request) -> dict[str, object]:
    try:
        report = await _materializer(request).materialize(slug)
        return report.to_dict()
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )
