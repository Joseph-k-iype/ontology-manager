"""Hub↔spoke alignment store.

Alignments are modeled as edges in a dedicated `alignment` FalkorDB graph,
keeping cross-ontology provenance out of the individual ontology graphs.

Edge kinds correspond to the RDF predicates a human reviewer can assert
between a spoke class (source) and a hub class (target):

    equivalentClass  → owl:equivalentClass
    subClassOf       → rdfs:subClassOf   (spoke ⊑ hub)
    exactMatch       → skos:exactMatch
    closeMatch       → skos:closeMatch
    relatedMatch     → skos:relatedMatch

The review workflow models three `status` values: `suggested` (created by
the suggester), `accepted` (reviewer approved), `rejected` (kept for audit
but excluded from reasoning overlays).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.core.exceptions import NotFoundError, ValidationFailed
from app.falkor.client import FalkorClient

ALIGNMENT_GRAPH = "alignment"

_KINDS = frozenset(
    {
        "equivalentClass",
        "subClassOf",
        "exactMatch",
        "closeMatch",
        "relatedMatch",
    }
)

_STATUSES = frozenset({"suggested", "accepted", "rejected"})


@dataclass
class Alignment:
    id: str
    source_slug: str
    source_iri: str
    target_slug: str
    target_iri: str
    kind: str
    status: str
    confidence: float
    justification: str
    asserted_by: str | None
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "sourceSlug": self.source_slug,
            "sourceIri": self.source_iri,
            "targetSlug": self.target_slug,
            "targetIri": self.target_iri,
            "kind": self.kind,
            "status": self.status,
            "confidence": self.confidence,
            "justification": self.justification,
            "assertedBy": self.asserted_by,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


def _alignment_id(source_slug: str, source_iri: str, target_slug: str, target_iri: str, kind: str) -> str:
    key = f"{source_slug}|{source_iri}|{target_slug}|{target_iri}|{kind}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def _row_to_alignment(row: dict[str, Any]) -> Alignment:
    return Alignment(
        id=row["id"],
        source_slug=row["sourceSlug"],
        source_iri=row["sourceIri"],
        target_slug=row["targetSlug"],
        target_iri=row["targetIri"],
        kind=row["kind"],
        status=row["status"],
        confidence=float(row.get("confidence") or 0.0),
        justification=row.get("justification") or "",
        asserted_by=row.get("assertedBy"),
        created_at=row["createdAt"],
        updated_at=row["updatedAt"],
    )


class AlignmentRepo:
    """CRUD for alignment edges in the `alignment` graph."""

    def __init__(self, falkor: FalkorClient) -> None:
        self._falkor = falkor
        self._prov: Any = None

    def set_prov(self, prov: Any) -> None:
        self._prov = prov

    async def _emit(
        self,
        type: str,
        *,
        source_slug: str | None,
        target_slug: str | None,
        payload: dict[str, Any],
        actor: str | None = None,
    ) -> None:
        if self._prov is None:
            return
        try:
            slug = f"{source_slug}→{target_slug}" if source_slug and target_slug else None
            await self._prov.record(
                type=type,
                target_slug=slug,
                payload=payload,
                actor=actor or "system",
            )
        except Exception:  # noqa: BLE001 — prov is best-effort
            pass

    async def ensure_ready(self) -> None:
        await self._falkor.ensure_indexes(ALIGNMENT_GRAPH, ["AlignClass"])

    async def upsert(
        self,
        *,
        source_slug: str,
        source_iri: str,
        target_slug: str,
        target_iri: str,
        kind: str,
        status: str = "suggested",
        confidence: float = 0.0,
        justification: str = "",
        asserted_by: str | None = None,
    ) -> Alignment:
        if kind not in _KINDS:
            raise ValidationFailed(f"unsupported alignment kind: {kind}")
        if status not in _STATUSES:
            raise ValidationFailed(f"unsupported alignment status: {status}")

        await self.ensure_ready()
        now = datetime.now(timezone.utc).isoformat()
        aid = _alignment_id(source_slug, source_iri, target_slug, target_iri, kind)

        cypher = """
        MERGE (s:AlignClass {iri: $sourceIri, slug: $sourceSlug})
        MERGE (t:AlignClass {iri: $targetIri, slug: $targetSlug})
        MERGE (s)-[e:ALIGNED {id: $id}]->(t)
        ON CREATE SET
            e.sourceSlug = $sourceSlug,
            e.sourceIri = $sourceIri,
            e.targetSlug = $targetSlug,
            e.targetIri = $targetIri,
            e.kind = $kind,
            e.status = $status,
            e.confidence = $confidence,
            e.justification = $justification,
            e.assertedBy = $assertedBy,
            e.createdAt = $now,
            e.updatedAt = $now
        ON MATCH SET
            e.kind = $kind,
            e.status = $status,
            e.confidence = $confidence,
            e.justification = $justification,
            e.assertedBy = coalesce($assertedBy, e.assertedBy),
            e.updatedAt = $now
        RETURN e.id AS id, e.sourceSlug AS sourceSlug, e.sourceIri AS sourceIri,
               e.targetSlug AS targetSlug, e.targetIri AS targetIri,
               e.kind AS kind, e.status AS status, e.confidence AS confidence,
               e.justification AS justification, e.assertedBy AS assertedBy,
               e.createdAt AS createdAt, e.updatedAt AS updatedAt
        """
        params = {
            "id": aid,
            "sourceSlug": source_slug,
            "sourceIri": source_iri,
            "targetSlug": target_slug,
            "targetIri": target_iri,
            "kind": kind,
            "status": status,
            "confidence": float(confidence),
            "justification": justification,
            "assertedBy": asserted_by,
            "now": now,
        }
        rows = await self._falkor.query(ALIGNMENT_GRAPH, cypher, params)
        if not rows:
            raise RuntimeError("alignment upsert returned no rows")
        result = _row_to_alignment(rows[0])
        await self._emit(
            f"alignment.{result.status}",
            source_slug=result.source_slug,
            target_slug=result.target_slug,
            payload={
                "id": result.id,
                "sourceIri": result.source_iri,
                "targetIri": result.target_iri,
                "kind": result.kind,
                "confidence": result.confidence,
            },
            actor=result.asserted_by,
        )
        return result

    async def set_status(self, alignment_id: str, status: str, *, asserted_by: str | None = None) -> Alignment:
        if status not in _STATUSES:
            raise ValidationFailed(f"unsupported alignment status: {status}")
        await self.ensure_ready()
        now = datetime.now(timezone.utc).isoformat()
        cypher = """
        MATCH ()-[e:ALIGNED {id: $id}]->()
        SET e.status = $status,
            e.assertedBy = coalesce($assertedBy, e.assertedBy),
            e.updatedAt = $now
        RETURN e.id AS id, e.sourceSlug AS sourceSlug, e.sourceIri AS sourceIri,
               e.targetSlug AS targetSlug, e.targetIri AS targetIri,
               e.kind AS kind, e.status AS status, e.confidence AS confidence,
               e.justification AS justification, e.assertedBy AS assertedBy,
               e.createdAt AS createdAt, e.updatedAt AS updatedAt
        """
        rows = await self._falkor.query(
            ALIGNMENT_GRAPH,
            cypher,
            {"id": alignment_id, "status": status, "assertedBy": asserted_by, "now": now},
        )
        if not rows:
            raise NotFoundError(f"alignment not found: {alignment_id}")
        result = _row_to_alignment(rows[0])
        await self._emit(
            f"alignment.{result.status}",
            source_slug=result.source_slug,
            target_slug=result.target_slug,
            payload={
                "id": result.id,
                "sourceIri": result.source_iri,
                "targetIri": result.target_iri,
                "kind": result.kind,
            },
            actor=result.asserted_by,
        )
        return result

    async def delete(self, alignment_id: str) -> None:
        await self.ensure_ready()
        await self._falkor.query(
            ALIGNMENT_GRAPH,
            "MATCH ()-[e:ALIGNED {id: $id}]->() DELETE e",
            {"id": alignment_id},
        )
        await self._emit(
            "alignment.delete",
            source_slug=None,
            target_slug=None,
            payload={"id": alignment_id},
        )

    async def list_for_pair(
        self,
        *,
        source_slug: str | None = None,
        target_slug: str | None = None,
        status: str | None = None,
    ) -> list[Alignment]:
        await self.ensure_ready()
        clauses: list[str] = []
        params: dict[str, Any] = {}
        if source_slug:
            clauses.append("e.sourceSlug = $sourceSlug")
            params["sourceSlug"] = source_slug
        if target_slug:
            clauses.append("e.targetSlug = $targetSlug")
            params["targetSlug"] = target_slug
        if status:
            if status not in _STATUSES:
                raise ValidationFailed(f"unsupported alignment status: {status}")
            clauses.append("e.status = $status")
            params["status"] = status
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        cypher = (
            "MATCH ()-[e:ALIGNED]->()"
            + where
            + " RETURN e.id AS id, e.sourceSlug AS sourceSlug, e.sourceIri AS sourceIri,"
            " e.targetSlug AS targetSlug, e.targetIri AS targetIri,"
            " e.kind AS kind, e.status AS status, e.confidence AS confidence,"
            " e.justification AS justification, e.assertedBy AS assertedBy,"
            " e.createdAt AS createdAt, e.updatedAt AS updatedAt"
            " ORDER BY e.updatedAt DESC"
        )
        rows = await self._falkor.query(ALIGNMENT_GRAPH, cypher, params)
        return [_row_to_alignment(r) for r in rows]

    async def get(self, alignment_id: str) -> Alignment:
        await self.ensure_ready()
        rows = await self._falkor.query(
            ALIGNMENT_GRAPH,
            "MATCH ()-[e:ALIGNED {id: $id}]->() RETURN "
            "e.id AS id, e.sourceSlug AS sourceSlug, e.sourceIri AS sourceIri,"
            "e.targetSlug AS targetSlug, e.targetIri AS targetIri,"
            "e.kind AS kind, e.status AS status, e.confidence AS confidence,"
            "e.justification AS justification, e.assertedBy AS assertedBy,"
            "e.createdAt AS createdAt, e.updatedAt AS updatedAt",
            {"id": alignment_id},
        )
        if not rows:
            raise NotFoundError(f"alignment not found: {alignment_id}")
        return _row_to_alignment(rows[0])
