"""Stitch together the provenance trail for a single :Individual.

The lineage of an individual is: which binding materialised it, which
datasource + table backed the binding, which ingest run wrote this
particular row, and which PROV-O activity triggered the run. The
service composes a report of connected nodes+edges so the frontend
can render it as a React Flow graph.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.bindings.repo import BindingRepo
from app.falkor.client import FalkorClient
from app.governance.prov import PROV_GRAPH, ProvService


@dataclass
class LineageNode:
    id: str
    kind: str  # individual | class | binding | datasource | ingest_run | activity
    label: str
    detail: str | None = None
    extras: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "detail": self.detail,
            "extras": self.extras,
        }


@dataclass
class LineageEdge:
    source: str
    target: str
    label: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"source": self.source, "target": self.target, "label": self.label}


@dataclass
class LineageReport:
    individual_iri: str
    ontology_slug: str
    class_iri: str | None
    nodes: list[LineageNode] = field(default_factory=list)
    edges: list[LineageEdge] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "individualIri": self.individual_iri,
            "ontologySlug": self.ontology_slug,
            "classIri": self.class_iri,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "warnings": self.warnings,
        }


class LineageService:
    def __init__(
        self,
        *,
        falkor: FalkorClient,
        binding_repo: BindingRepo,
        prov: ProvService | None = None,
    ) -> None:
        self._falkor = falkor
        self._binding_repo = binding_repo
        self._prov = prov

    async def for_individual(
        self, ontology_slug: str, individual_iri: str
    ) -> LineageReport:
        report = LineageReport(
            individual_iri=individual_iri,
            ontology_slug=ontology_slug,
            class_iri=None,
        )
        graph = f"onto:{ontology_slug}"

        class_iri: str | None = None
        try:
            rows = await self._falkor.query(
                graph,
                """
                MATCH (i:Individual {iri: $iri})-[:INSTANCE_OF]->(c:Class)
                RETURN c.iri AS iri LIMIT 1
                """,
                {"iri": individual_iri},
            )
            if rows:
                class_iri = rows[0].get("iri")
        except Exception as e:  # pragma: no cover - exercised with fake clients
            report.warnings.append(f"class lookup failed: {e}")

        report.class_iri = class_iri

        indiv_node = LineageNode(
            id=f"ind:{individual_iri}",
            kind="individual",
            label=individual_iri.rsplit(":", 1)[-1] or individual_iri,
            detail=individual_iri,
        )
        report.nodes.append(indiv_node)

        if class_iri:
            class_node = LineageNode(
                id=f"cls:{class_iri}",
                kind="class",
                label=class_iri.rsplit(":", 1)[-1] or class_iri,
                detail=class_iri,
            )
            report.nodes.append(class_node)
            report.edges.append(
                LineageEdge(
                    source=class_node.id,
                    target=indiv_node.id,
                    label="instanceOf",
                )
            )

        bindings = []
        if class_iri:
            bindings = await self._binding_repo.list_bindings(class_iri=class_iri)

        if not bindings and class_iri:
            report.warnings.append(
                f"no bindings registered for {class_iri} — this individual "
                "was likely authored in the UI, not materialised."
            )

        for b in bindings:
            bind_node = LineageNode(
                id=f"binding:{b.id}",
                kind="binding",
                label=f"{b.mode.value} · {b.table}",
                detail=b.iri_template,
                extras={
                    "mode": b.mode.value,
                    "datasourceId": b.datasource_id,
                    "table": b.table,
                    "projectId": b.project_id,
                },
            )
            report.nodes.append(bind_node)
            if class_iri:
                report.edges.append(
                    LineageEdge(
                        source=bind_node.id,
                        target=f"cls:{class_iri}",
                        label="binds",
                    )
                )

            ds_node = LineageNode(
                id=f"ds:{b.datasource_id}",
                kind="datasource",
                label=f"datasource #{b.datasource_id}",
                detail=b.table,
                extras={"table": b.table},
            )
            report.nodes.append(ds_node)
            report.edges.append(
                LineageEdge(source=ds_node.id, target=bind_node.id, label="source")
            )

            runs = await self._binding_repo.list_runs(binding_id=b.id, limit=5)
            for r in runs:
                run_node = LineageNode(
                    id=f"run:{r.id}",
                    kind="ingest_run",
                    label=f"run #{r.id} · {r.status.value}",
                    detail=f"{r.rows_upserted}/{r.rows_seen} rows",
                    extras={
                        "status": r.status.value,
                        "startedAt": r.started_at,
                        "finishedAt": r.finished_at,
                        "rowsUpserted": r.rows_upserted,
                        "rowsSeen": r.rows_seen,
                        "error": r.error,
                    },
                )
                report.nodes.append(run_node)
                report.edges.append(
                    LineageEdge(
                        source=run_node.id,
                        target=bind_node.id,
                        label="ingested by",
                    )
                )

        if self._prov is not None:
            try:
                acts = await self._list_activities(
                    target_iri=individual_iri,
                    class_iri=class_iri,
                    slug=ontology_slug,
                )
                for a in acts:
                    node = LineageNode(
                        id=f"act:{a.iri}",
                        kind="activity",
                        label=a.type,
                        detail=f"{a.actor} · {a.ended_at}",
                        extras={
                            "type": a.type,
                            "actor": a.actor,
                            "role": a.role,
                            "endedAt": a.ended_at,
                            "projectId": a.project_id,
                        },
                    )
                    report.nodes.append(node)
                    report.edges.append(
                        LineageEdge(
                            source=node.id,
                            target=indiv_node.id,
                            label="activity",
                        )
                    )
            except Exception as e:
                report.warnings.append(f"prov lookup failed: {e}")

        return report

    async def _list_activities(
        self,
        *,
        target_iri: str,
        class_iri: str | None,
        slug: str,
    ) -> list[Any]:
        assert self._prov is not None
        cypher = """
        MATCH (a:Activity)
        WHERE a.targetIri = $iri
           OR a.targetIri = $classIri
           OR (a.targetSlug = $slug AND a.targetIri IS NULL)
        RETURN a.iri AS iri, a.type AS type, a.targetSlug AS targetSlug,
               a.targetIri AS targetIri, a.projectId AS projectId,
               a.datasourceId AS datasourceId,
               a.actor AS actor, a.role AS role,
               a.startedAt AS startedAt, a.endedAt AS endedAt,
               a.payloadJson AS payloadJson
        ORDER BY a.endedAt DESC
        LIMIT 20
        """
        rows = await self._falkor.query(
            PROV_GRAPH,
            cypher,
            {"iri": target_iri, "classIri": class_iri, "slug": slug},
        )
        from app.governance.prov import _row_to_activity

        return [_row_to_activity(r) for r in rows]
