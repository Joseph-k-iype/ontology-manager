"""Ingest-wizard routes: AI-assisted CSV → ontology + binding proposal.

The wizard uploads a CSV (out-of-band; the backend mounts the file via
a path provided in the request) or references one already on disk. The
agent proposes a class + binding; the user accepts/edits via the
existing ontology + binding endpoints.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.agents.csv_to_ontology import CSVToOntologyAgent

router = APIRouter(tags=["ingest"])


class CSVProposeRequest(BaseModel):
    csv_path: str = Field(alias="csvPath")
    namespace: str = Field(default="ds")
    sample_rows: int = Field(default=50, alias="sampleRows", ge=1, le=500)

    class Config:
        populate_by_name = True


def _agent(request: Request) -> CSVToOntologyAgent:
    svc = getattr(request.app.state, "csv_to_ontology_agent", None)
    if svc is None:
        raise HTTPException(
            status_code=500,
            detail={"message": "csv_to_ontology agent not initialised"},
        )
    return svc


@router.post("/ingest/csv-to-ontology")
async def csv_to_ontology(
    payload: CSVProposeRequest, request: Request
) -> dict[str, Any]:
    if not Path(payload.csv_path).exists():
        raise HTTPException(
            status_code=404, detail={"message": f"csv not found: {payload.csv_path}"}
        )
    agent = _agent(request)
    proposal = await agent.propose(
        csv_path=payload.csv_path,
        namespace=payload.namespace,
        sample_rows=payload.sample_rows,
    )
    return proposal.to_dict()
