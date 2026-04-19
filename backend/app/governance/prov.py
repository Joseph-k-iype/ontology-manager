"""PROV-O activity emission.

Every state-changing operation in the app records a `:Activity` node in
the dedicated `prov` FalkorDB graph. This is the audit trail a steward
uses to answer "who changed what, when, and why?"

The Activity shape (per RDF_LPG_MAPPING.md §18):

    (:Activity {
        iri,
        type,              # e.g. "ontology.upsertClass", "alignment.accept"
        targetSlug,        # scope — the ontology or alignment pair affected
        targetIri,         # optional — the specific class/individual IRI
        projectId,         # optional — v2 project scoping (SQLite FK, int)
        datasourceId,      # optional — v2 binding scoping (SQLite FK, int)
        actor,             # user id, or "system" for background jobs
        role,              # RBAC role at time of action
        startedAt,
        endedAt,
        payloadJson,       # opaque structured context (validated upstream)
    })

We do *not* overlay WAS_GENERATED_BY / WAS_DERIVED_FROM edges on the
ontology graphs for the MVP — the activity itself is the audit primitive
and keeps the prov graph self-contained. Inferred edges still carry
`inferredBy: activityIri` inline on the edge when a reasoner writes them.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.falkor.client import FalkorClient

PROV_GRAPH = "prov"
_PROV_NS = "urn:prov:activity:"


@dataclass
class ProvActivity:
    iri: str
    type: str
    target_slug: str | None
    target_iri: str | None
    actor: str
    role: str | None
    started_at: str
    ended_at: str
    payload: dict[str, Any]
    project_id: int | None = None
    datasource_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "iri": self.iri,
            "type": self.type,
            "targetSlug": self.target_slug,
            "targetIri": self.target_iri,
            "projectId": self.project_id,
            "datasourceId": self.datasource_id,
            "actor": self.actor,
            "role": self.role,
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "payload": self.payload,
        }


def _row_to_activity(row: dict[str, Any]) -> ProvActivity:
    raw = row.get("payloadJson")
    payload: dict[str, Any] = {}
    if isinstance(raw, str) and raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"_raw": raw}
    pid_raw = row.get("projectId")
    dsid_raw = row.get("datasourceId")
    return ProvActivity(
        iri=row["iri"],
        type=row["type"],
        target_slug=row.get("targetSlug"),
        target_iri=row.get("targetIri"),
        project_id=int(pid_raw) if pid_raw is not None else None,
        datasource_id=int(dsid_raw) if dsid_raw is not None else None,
        actor=row.get("actor") or "system",
        role=row.get("role"),
        started_at=row["startedAt"],
        ended_at=row["endedAt"],
        payload=payload,
    )


class ProvService:
    def __init__(self, falkor: FalkorClient) -> None:
        self._falkor = falkor

    async def record(
        self,
        *,
        type: str,
        target_slug: str | None = None,
        target_iri: str | None = None,
        project_id: int | None = None,
        datasource_id: int | None = None,
        actor: str = "system",
        role: str | None = None,
        started_at: datetime | None = None,
        payload: dict[str, Any] | None = None,
    ) -> ProvActivity:
        now = datetime.now(timezone.utc)
        start = (started_at or now).isoformat()
        end = now.isoformat()
        iri = f"{_PROV_NS}{uuid.uuid4()}"
        payload_json = json.dumps(payload or {}, default=str, sort_keys=True)
        cypher = """
        CREATE (a:Activity {
            iri: $iri,
            type: $type,
            targetSlug: $targetSlug,
            targetIri: $targetIri,
            projectId: $projectId,
            datasourceId: $datasourceId,
            actor: $actor,
            role: $role,
            startedAt: $startedAt,
            endedAt: $endedAt,
            payloadJson: $payloadJson
        })
        RETURN a.iri AS iri, a.type AS type, a.targetSlug AS targetSlug,
               a.targetIri AS targetIri, a.projectId AS projectId,
               a.datasourceId AS datasourceId,
               a.actor AS actor, a.role AS role,
               a.startedAt AS startedAt, a.endedAt AS endedAt,
               a.payloadJson AS payloadJson
        """
        rows = await self._falkor.query(
            PROV_GRAPH,
            cypher,
            {
                "iri": iri,
                "type": type,
                "targetSlug": target_slug,
                "targetIri": target_iri,
                "projectId": project_id,
                "datasourceId": datasource_id,
                "actor": actor,
                "role": role,
                "startedAt": start,
                "endedAt": end,
                "payloadJson": payload_json,
            },
        )
        return _row_to_activity(rows[0])

    async def list_for_slug(
        self, slug: str, limit: int = 100
    ) -> list[ProvActivity]:
        cypher = """
        MATCH (a:Activity)
        WHERE a.targetSlug = $slug
        RETURN a.iri AS iri, a.type AS type, a.targetSlug AS targetSlug,
               a.targetIri AS targetIri, a.projectId AS projectId,
               a.datasourceId AS datasourceId,
               a.actor AS actor, a.role AS role,
               a.startedAt AS startedAt, a.endedAt AS endedAt,
               a.payloadJson AS payloadJson
        ORDER BY a.endedAt DESC
        LIMIT $limit
        """
        rows = await self._falkor.query(
            PROV_GRAPH, cypher, {"slug": slug, "limit": int(limit)}
        )
        return [_row_to_activity(r) for r in rows]

    async def list_for_project(
        self, project_id: int, limit: int = 100
    ) -> list[ProvActivity]:
        cypher = """
        MATCH (a:Activity)
        WHERE a.projectId = $projectId
        RETURN a.iri AS iri, a.type AS type, a.targetSlug AS targetSlug,
               a.targetIri AS targetIri, a.projectId AS projectId,
               a.datasourceId AS datasourceId,
               a.actor AS actor, a.role AS role,
               a.startedAt AS startedAt, a.endedAt AS endedAt,
               a.payloadJson AS payloadJson
        ORDER BY a.endedAt DESC
        LIMIT $limit
        """
        rows = await self._falkor.query(
            PROV_GRAPH, cypher, {"projectId": int(project_id), "limit": int(limit)}
        )
        return [_row_to_activity(r) for r in rows]

    async def list_recent(self, limit: int = 100) -> list[ProvActivity]:
        cypher = """
        MATCH (a:Activity)
        RETURN a.iri AS iri, a.type AS type, a.targetSlug AS targetSlug,
               a.targetIri AS targetIri, a.projectId AS projectId,
               a.datasourceId AS datasourceId,
               a.actor AS actor, a.role AS role,
               a.startedAt AS startedAt, a.endedAt AS endedAt,
               a.payloadJson AS payloadJson
        ORDER BY a.endedAt DESC
        LIMIT $limit
        """
        rows = await self._falkor.query(PROV_GRAPH, cypher, {"limit": int(limit)})
        return [_row_to_activity(r) for r in rows]
