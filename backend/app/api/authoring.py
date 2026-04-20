"""Conversational ontology authoring assistant."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth.rbac import Identity, Role, require_role

router = APIRouter(tags=["authoring"])


class ProposeRequest(BaseModel):
    ontology: str = Field(min_length=1, max_length=80)
    intent: str = Field(min_length=1, max_length=2000)


@router.post("/authoring/propose", response_model=None)
async def propose(
    request: Request,
    payload: ProposeRequest,
    _: Identity = Depends(require_role(Role.SME)),
) -> dict[str, Any]:
    agent = getattr(request.app.state, "authoring_assistant", None)
    if agent is None:
        raise HTTPException(
            status_code=500,
            detail={"message": "authoring assistant not initialized"},
        )
    proposal = await agent.propose(
        ontology_slug=payload.ontology, intent=payload.intent
    )
    return proposal.to_dict()
