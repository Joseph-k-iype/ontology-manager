"""Executive dashboard aggregator.

One coroutine, one response. Everything it reports is computed at
read time from the existing stores — no materialised KPIs — so the
numbers are always current.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

try:
    from app.core.logging import get_logger
except ImportError:  # pragma: no cover
    def get_logger(name: str) -> logging.Logger:
        return logging.getLogger(name)

from app.alignment.repo import AlignmentRepo
from app.bindings.repo import BindingRepo
from app.falkor.client import FalkorClient
from app.glossary.repo import GlossaryRepo
from app.governance.prov import ProvService
from app.ontology.service import OntologyService
from app.projects.service import ProjectService

log = get_logger(__name__)


@dataclass
class ProjectSnapshot:
    project_id: int
    name: str
    slug: str
    ontologies: list[str] = field(default_factory=list)
    bindings: int = 0
    last_ingest: str | None = None
    healthy_ingests: int = 0
    failed_ingests: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "projectId": self.project_id,
            "name": self.name,
            "slug": self.slug,
            "ontologies": list(self.ontologies),
            "bindings": self.bindings,
            "lastIngest": self.last_ingest,
            "healthyIngests": self.healthy_ingests,
            "failedIngests": self.failed_ingests,
        }


@dataclass
class DashboardSummary:
    projects: int = 0
    ontologies: dict[str, int] = field(default_factory=dict)  # role -> count
    classes: int = 0
    individuals: int = 0
    bindings: int = 0
    alignments: dict[str, int] = field(default_factory=dict)  # status -> count
    glossary: dict[str, int] = field(default_factory=dict)  # status -> count
    ingest: dict[str, int] = field(default_factory=dict)  # status -> count
    recent_activities: list[dict[str, Any]] = field(default_factory=list)
    per_project: list[ProjectSnapshot] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "projects": self.projects,
            "ontologies": dict(self.ontologies),
            "classes": self.classes,
            "individuals": self.individuals,
            "bindings": self.bindings,
            "alignments": dict(self.alignments),
            "glossary": dict(self.glossary),
            "ingest": dict(self.ingest),
            "recentActivities": list(self.recent_activities),
            "perProject": [p.to_dict() for p in self.per_project],
        }


class DashboardService:
    """Cross-module read-only aggregator. Safe to call often."""

    def __init__(
        self,
        *,
        falkor: FalkorClient,
        ontology: OntologyService,
        project: ProjectService,
        binding_repo: BindingRepo,
        alignment_repo: AlignmentRepo,
        glossary_repo: GlossaryRepo,
        prov: ProvService,
    ) -> None:
        self._falkor = falkor
        self._ontology = ontology
        self._project = project
        self._binding_repo = binding_repo
        self._alignment_repo = alignment_repo
        self._glossary_repo = glossary_repo
        self._prov = prov

    async def summary(self, *, activity_limit: int = 25) -> DashboardSummary:
        summary = DashboardSummary()

        # Projects.
        projects = await self._project.list_projects()
        summary.projects = len(projects)

        # Ontologies.
        onts = await self._ontology.list()
        for o in onts:
            role = str(o.role)
            summary.ontologies[role] = summary.ontologies.get(role, 0) + 1
            try:
                rows = await self._falkor.query(
                    o.graph_key(),
                    """
                    MATCH (c:Class) WITH count(c) AS klass
                    MATCH (i:Individual) WITH klass, count(i) AS individ
                    RETURN klass, individ
                    """,
                    {},
                )
                if rows:
                    summary.classes += int(rows[0].get("klass") or 0)
                    summary.individuals += int(rows[0].get("individ") or 0)
            except Exception as exc:  # pragma: no cover
                log.warning("dashboard.graph_stats_failed %s %s", o.slug, exc)

        # Bindings + ingest runs.
        all_bindings = await self._binding_repo.list_bindings()
        summary.bindings = len(all_bindings)
        for b in all_bindings:
            runs = await self._binding_repo.list_runs(binding_id=b.id, limit=1)
            last = runs[0] if runs else None
            status = last.status.value if last else "never"
            summary.ingest[status] = summary.ingest.get(status, 0) + 1

        # Alignments funnel.
        alignments = await self._alignment_repo.list_for_pair()
        for a in alignments:
            summary.alignments[a.status] = summary.alignments.get(a.status, 0) + 1

        # Glossary workflow.
        gloss = await self._glossary_repo.list_all()
        for g in gloss:
            key = g.status.value
            summary.glossary[key] = summary.glossary.get(key, 0) + 1

        # Recent activities.
        acts = await self._prov.list_recent(limit=activity_limit)
        summary.recent_activities = [a.to_dict() for a in acts]

        # Per-project snapshot.
        for p in projects:
            pos = await self._project.list_project_ontologies(p.id)
            b_list = [b for b in all_bindings if b.project_id == p.id]
            healthy = 0
            failed = 0
            last_ingest: str | None = None
            for b in b_list:
                runs = await self._binding_repo.list_runs(binding_id=b.id, limit=1)
                if not runs:
                    continue
                r = runs[0]
                if r.status.value == "ok":
                    healthy += 1
                elif r.status.value in ("failed", "schema_drift"):
                    failed += 1
                if r.finished_at and (last_ingest is None or r.finished_at > last_ingest):
                    last_ingest = r.finished_at
            summary.per_project.append(
                ProjectSnapshot(
                    project_id=p.id,
                    name=p.name,
                    slug=p.slug,
                    ontologies=[po.ontology_slug for po in pos],
                    bindings=len(b_list),
                    last_ingest=last_ingest,
                    healthy_ingests=healthy,
                    failed_ingests=failed,
                )
            )

        return summary
