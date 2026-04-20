"""Workspace-scoped core ontology routes.

The unified-Thing root. Used by the Thing Atlas UI and by the
alignment canvas to offer 'rehome under a different core sibling'.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.auth.rbac import Identity, Role, require_role
from app.core_ontology.anchor import AnchorRepo
from app.core_ontology.seed import CORE_CLASSES
from app.core_ontology.thing_tree import ThingTreeBuilder

router = APIRouter(prefix="/core", tags=["core"])


def _anchor_repo(request: Request) -> AnchorRepo:
    repo = getattr(request.app.state, "anchor_repo", None)
    if repo is None:
        raise HTTPException(status_code=500, detail={"message": "anchor repo not initialized"})
    return repo


def _builder(request: Request) -> ThingTreeBuilder:
    b = getattr(request.app.state, "thing_tree_builder", None)
    if b is None:
        raise HTTPException(
            status_code=500, detail={"message": "thing tree builder not initialized"}
        )
    return b


@router.get("/classes", response_model=None)
async def list_core_classes() -> list[dict[str, Any]]:
    """Return the six universal classes (Thing + siblings)."""
    return [
        {
            "iri": c["iri"],
            "label": c["label"],
            "definition": c["definition"],
            "parent": c["parent"],
        }
        for c in CORE_CLASSES
    ]


@router.get("/thing-tree", response_model=None)
async def get_thing_tree(
    request: Request,
    project_id: int | None = Query(None, alias="projectId"),
    depth: int | None = Query(None, ge=0, le=20),
    limit: int = Query(5000, ge=1, le=50000),
) -> dict[str, Any]:
    """Return the unified class tree rooted at :Thing.

    - `projectId` — optional; when set, limits the atlas to ontologies
      attached to that project. When absent, the whole workspace is
      returned.
    - `depth` — optional BFS depth cap from :Thing. Handy for executive
      views that just want a few tiers.
    - `limit` — node cap; nearest-to-:Thing wins when truncated.
    """
    tree = await _builder(request).build(project_id=project_id, depth=depth, node_limit=limit)
    return tree.to_dict()


class RehomeAnchor(BaseModel):
    child_iri: str = Field(alias="childIri")
    thing_iri: str = Field(alias="thingIri")  # must be one of the six core IRIs

    class Config:
        populate_by_name = True


@router.post("/anchors/{spoke_slug}", response_model=None)
async def rehome_anchor(
    request: Request,
    spoke_slug: str,
    payload: RehomeAnchor,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> dict[str, Any]:
    """Move a spoke root under a different core sibling.

    Only the core IRIs returned by GET /core/classes are allowed as
    `thingIri`. This also flips `source` from 'auto-anchor' to
    'user-anchor' so the UI can reflect the curation.
    """
    allowed_iris = {c["iri"] for c in CORE_CLASSES}
    if payload.thing_iri not in allowed_iris:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "thingIri must be one of the core classes",
                "allowed": sorted(allowed_iris),
            },
        )
    edge = await _anchor_repo(request).upsert(
        spoke_slug=spoke_slug,
        child_iri=payload.child_iri,
        thing_iri=payload.thing_iri,
        source="user-anchor",
    )
    prov = getattr(request.app.state, "prov_service", None)
    if prov is not None:
        try:
            await prov.record(
                type="core.anchor.rehome",
                target_slug=spoke_slug,
                target_iri=payload.child_iri,
                actor=identity.actor,
                role=identity.role.value,
                payload={"thingIri": payload.thing_iri},
            )
        except Exception:  # noqa: BLE001
            pass
    return edge.to_dict()


@router.get("/anchors/{spoke_slug}", response_model=None)
async def list_anchors(request: Request, spoke_slug: str) -> list[dict[str, Any]]:
    return [e.to_dict() for e in await _anchor_repo(request).list_for_slug(spoke_slug)]


@router.delete("/anchors/{spoke_slug}/{child_iri:path}", status_code=204)
async def remove_anchor(
    request: Request,
    spoke_slug: str,
    child_iri: str,
    identity: Identity = Depends(require_role(Role.ARCHITECT)),
) -> None:
    # We don't currently support deleting a single anchor explicitly; the
    # common case is 'refresh the whole spoke', which happens on re-import.
    # Exposing the delete endpoint keeps the UI honest for curation flows.
    repo = _anchor_repo(request)
    async with __import__("aiosqlite").connect(repo._sqlite_path) as db:  # type: ignore[attr-defined]
        await db.execute(
            "DELETE FROM anchor_edges WHERE spoke_slug = ? AND child_iri = ?",
            (spoke_slug, child_iri),
        )
        await db.commit()
