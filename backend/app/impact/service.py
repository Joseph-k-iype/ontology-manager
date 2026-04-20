"""Compute a change-impact report for a single class IRI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.bindings.repo import BindingRepo
from app.falkor.client import FalkorClient


@dataclass
class ImpactDep:
    kind: str  # "subclass" | "individual" | "object_property" | "datatype_property" | "binding" | "alignment"
    iri: str
    label: str | None
    detail: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "iri": self.iri,
            "label": self.label,
            "detail": self.detail,
        }


@dataclass
class ImpactReport:
    class_iri: str
    ontology_slug: str
    counts: dict[str, int] = field(default_factory=dict)
    deps: list[ImpactDep] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def total(self) -> int:
        return sum(self.counts.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "classIri": self.class_iri,
            "ontologySlug": self.ontology_slug,
            "counts": dict(self.counts),
            "total": self.total(),
            "deps": [d.to_dict() for d in self.deps],
            "warnings": list(self.warnings),
        }


class ImpactService:
    """Bundles per-dependency-kind Cypher probes into one report."""

    def __init__(
        self,
        *,
        falkor: FalkorClient,
        binding_repo: BindingRepo | None = None,
    ) -> None:
        self._falkor = falkor
        self._binding_repo = binding_repo

    async def analyze(
        self, *, ontology_slug: str, class_iri: str, detail_limit: int = 25
    ) -> ImpactReport:
        graph = f"onto:{ontology_slug}"
        report = ImpactReport(class_iri=class_iri, ontology_slug=ontology_slug)

        await self._probe_subclasses(graph, class_iri, report, detail_limit)
        await self._probe_individuals(graph, class_iri, report, detail_limit)
        await self._probe_properties(graph, class_iri, report, detail_limit)
        await self._probe_bindings(class_iri, report, detail_limit)
        await self._probe_alignments(class_iri, report, detail_limit)

        return report

    # ---------- probes ----------

    async def _probe_subclasses(
        self, graph: str, class_iri: str, report: ImpactReport, limit: int
    ) -> None:
        rows = await self._safe_query(
            graph,
            """
            MATCH (c:Class)-[:SUBCLASS_OF*1..]->(parent:Class {iri: $iri})
            RETURN DISTINCT c.iri AS iri, c.label AS label
            LIMIT $limit
            """,
            {"iri": class_iri, "limit": limit},
            report,
            warning="subclass probe failed",
        )
        count_rows = await self._safe_query(
            graph,
            """
            MATCH (c:Class)-[:SUBCLASS_OF*1..]->(parent:Class {iri: $iri})
            RETURN count(DISTINCT c) AS n
            """,
            {"iri": class_iri},
            report,
            warning="subclass count failed",
        )
        total = _first_int(count_rows, "n")
        report.counts["subclasses"] = total
        for r in rows:
            report.deps.append(
                ImpactDep(
                    kind="subclass",
                    iri=r["iri"],
                    label=r.get("label"),
                    detail=None,
                )
            )

    async def _probe_individuals(
        self, graph: str, class_iri: str, report: ImpactReport, limit: int
    ) -> None:
        rows = await self._safe_query(
            graph,
            """
            MATCH (i:Individual)-[:INSTANCE_OF]->(c:Class {iri: $iri})
            RETURN i.iri AS iri, i.label AS label
            LIMIT $limit
            """,
            {"iri": class_iri, "limit": limit},
            report,
            warning="individual probe failed",
        )
        count_rows = await self._safe_query(
            graph,
            """
            MATCH (i:Individual)-[:INSTANCE_OF]->(c:Class {iri: $iri})
            RETURN count(i) AS n
            """,
            {"iri": class_iri},
            report,
            warning="individual count failed",
        )
        report.counts["individuals"] = _first_int(count_rows, "n")
        for r in rows:
            report.deps.append(
                ImpactDep(
                    kind="individual",
                    iri=r["iri"],
                    label=r.get("label"),
                    detail=None,
                )
            )

    async def _probe_properties(
        self, graph: str, class_iri: str, report: ImpactReport, limit: int
    ) -> None:
        rows = await self._safe_query(
            graph,
            """
            MATCH (p)-[r:DOMAIN|RANGE]->(c:Class {iri: $iri})
            WHERE p:ObjectProperty OR p:DatatypeProperty
            RETURN p.iri AS iri, p.label AS label,
                   type(r) AS relkind, labels(p) AS kinds
            LIMIT $limit
            """,
            {"iri": class_iri, "limit": limit},
            report,
            warning="property probe failed",
        )
        obj_count = 0
        data_count = 0
        for r in rows:
            kinds = r.get("kinds") or []
            pkind = "object_property" if "ObjectProperty" in kinds else "datatype_property"
            if pkind == "object_property":
                obj_count += 1
            else:
                data_count += 1
            report.deps.append(
                ImpactDep(
                    kind=pkind,
                    iri=r["iri"],
                    label=r.get("label"),
                    detail=str(r.get("relkind") or ""),
                )
            )
        report.counts["objectProperties"] = obj_count
        report.counts["datatypeProperties"] = data_count

    async def _probe_bindings(
        self, class_iri: str, report: ImpactReport, limit: int
    ) -> None:
        if self._binding_repo is None:
            report.counts["bindings"] = 0
            return
        bindings = await self._binding_repo.list_bindings(class_iri=class_iri)
        report.counts["bindings"] = len(bindings)
        for b in bindings[:limit]:
            report.deps.append(
                ImpactDep(
                    kind="binding",
                    iri=str(b.id),
                    label=b.table,
                    detail=(
                        f"project {b.project_id} · datasource {b.datasource_id} "
                        f"· {b.mode.value}"
                    ),
                )
            )

    async def _probe_alignments(
        self, class_iri: str, report: ImpactReport, limit: int
    ) -> None:
        rows = await self._safe_query(
            "alignment",
            """
            MATCH (a)-[r]->(b)
            WHERE a.iri = $iri OR b.iri = $iri
            RETURN a.iri AS source, b.iri AS target,
                   type(r) AS kind, r.status AS status
            LIMIT $limit
            """,
            {"iri": class_iri, "limit": limit},
            report,
            warning="alignment probe failed",
        )
        count_rows = await self._safe_query(
            "alignment",
            """
            MATCH (a)-[r]->(b)
            WHERE a.iri = $iri OR b.iri = $iri
            RETURN count(r) AS n
            """,
            {"iri": class_iri},
            report,
            warning="alignment count failed",
        )
        report.counts["alignments"] = _first_int(count_rows, "n")
        for r in rows:
            other = r["target"] if r["source"] == class_iri else r["source"]
            report.deps.append(
                ImpactDep(
                    kind="alignment",
                    iri=other,
                    label=None,
                    detail=f"{r.get('kind')} · {r.get('status') or 'unknown'}",
                )
            )

    async def _safe_query(
        self,
        graph: str,
        cypher: str,
        params: dict[str, Any],
        report: ImpactReport,
        *,
        warning: str,
    ) -> list[dict[str, Any]]:
        try:
            return await self._falkor.query(graph, cypher, params)
        except Exception as exc:  # pragma: no cover — best-effort
            report.warnings.append(f"{warning}: {exc}")
            return []


def _first_int(rows: list[dict[str, Any]], key: str) -> int:
    if not rows:
        return 0
    val = rows[0].get(key, 0)
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0
