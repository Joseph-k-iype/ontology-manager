"""Query routes — raw read-only Cypher + NL→Cypher."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.agents import NL2CypherAgent
from app.auth.rbac import Role, require_role
from app.core.exceptions import DomainError
from app.ontology.service import OntologyService
from app.query import CypherExecutor, CypherGuardError, validate_cypher

router = APIRouter(prefix="/query", tags=["query"])


class CypherBody(BaseModel):
    slug: str
    cypher: str


class NLBody(BaseModel):
    slug: str
    prompt: str


def _ontology(request: Request) -> OntologyService:
    return request.app.state.ontology_service  # type: ignore[no-any-return]


def _executor(request: Request) -> CypherExecutor:
    return request.app.state.cypher_executor  # type: ignore[no-any-return]


def _nl_agent(request: Request) -> NL2CypherAgent:
    return request.app.state.nl2cypher_agent  # type: ignore[no-any-return]


@router.post(
    "/cypher",
    dependencies=[Depends(require_role(Role.ARCHITECT, Role.DEVELOPER, Role.STEWARD))],
)
async def run_cypher(body: CypherBody, request: Request) -> dict[str, Any]:
    guardrails = request.app.state.config.guardrails.nl2cypher
    try:
        validated = validate_cypher(body.cypher, guardrails)
    except CypherGuardError as exc:
        raise HTTPException(status_code=400, detail={"code": "query_rejected", "message": str(exc)})
    try:
        ont = await _ontology(request).get_by_slug(body.slug)
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )
    result = await _executor(request).run(
        ont.graph_key(),
        validated.cypher,
        timeout_seconds=guardrails.query_timeout_seconds,
    )
    return {
        **result.to_dict(),
        "injectedLimit": validated.injected_limit,
        "notes": validated.notes,
    }


@router.post(
    "/nl",
    dependencies=[Depends(require_role(Role.ARCHITECT, Role.DEVELOPER, Role.STEWARD))],
)
async def run_nl(body: NLBody, request: Request) -> dict[str, Any]:
    try:
        result = await _nl_agent(request).run(body.slug, body.prompt)
    except DomainError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        )
    return result.to_dict()
