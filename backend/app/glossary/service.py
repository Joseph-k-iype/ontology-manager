"""Derived business glossary — projects classes + concepts into SKOS terms.

The glossary is read-mostly: on every list call, we scan the ontology
graphs once for `:Class` and `:Concept` nodes with labels or
definitions, then overlay the steward's workflow state from
`GlossaryRepo`. No denormalised store; the graph remains the source of
truth for what a term *means*, while SQLite holds only *status*.

Exports to CSV are a single join — useful for Confluence / Data
Product catalogue imports.
"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass
from typing import Any

try:
    from app.core.logging import get_logger
except ImportError:  # pragma: no cover
    def get_logger(name: str) -> logging.Logger:
        return logging.getLogger(name)

from app.falkor.client import FalkorClient
from app.glossary.models import GlossaryStatus, GlossaryTerm
from app.glossary.repo import GlossaryRepo
from app.ontology.service import OntologyService

log = get_logger(__name__)


@dataclass
class GlossaryFilters:
    q: str | None = None
    status: GlossaryStatus | None = None
    ontology_slug: str | None = None
    kind: str | None = None  # "class" | "concept"


class GlossaryService:
    """Projects ontology classes/concepts + SQLite status into glossary terms."""

    def __init__(
        self,
        *,
        falkor: FalkorClient,
        ontology: OntologyService,
        repo: GlossaryRepo,
        prov: Any = None,
    ) -> None:
        self._falkor = falkor
        self._ontology = ontology
        self._repo = repo
        self._prov = prov

    async def list_terms(
        self, filters: GlossaryFilters | None = None
    ) -> list[GlossaryTerm]:
        filt = filters or GlossaryFilters()
        # Pull raw terms.
        terms: list[GlossaryTerm] = []
        onts = await self._ontology.list()
        for o in onts:
            if filt.ontology_slug and o.slug != filt.ontology_slug:
                continue
            try:
                rows = await self._falkor.query(
                    o.graph_key(),
                    """
                    MATCH (n)
                    WHERE (n:Class OR n:Concept)
                      AND coalesce(n.label, '') <> ''
                    RETURN n.iri AS iri,
                           n.label AS label,
                           n.definition AS definition,
                           n.prefLabels AS prefLabels,
                           n.altLabels AS altLabels,
                           labels(n) AS labels
                    """,
                    {},
                )
            except Exception as exc:  # pragma: no cover — best-effort scan
                log.warning("glossary.scan_failed %s %s", o.slug, exc)
                continue
            for r in rows:
                labels_list = r.get("labels") or []
                kind = "class" if "Class" in labels_list else "concept"
                if filt.kind and filt.kind != kind:
                    continue
                terms.append(
                    GlossaryTerm(
                        iri=r["iri"],
                        kind=kind,
                        ontology_slug=o.slug,
                        label=r.get("label") or _local_name(r["iri"]),
                        definition=r.get("definition"),
                        pref_labels=_as_str_list(r.get("prefLabels")),
                        alt_labels=_as_str_list(r.get("altLabels")),
                    )
                )

        # Apply keyword filter.
        if filt.q:
            q_low = filt.q.lower()
            terms = [
                t
                for t in terms
                if q_low in t.label.lower()
                or q_low in (t.definition or "").lower()
                or q_low in t.iri.lower()
            ]

        # Overlay steward status.
        status_map = await self._repo.get_many([t.iri for t in terms])
        for t in terms:
            rec = status_map.get(t.iri)
            if rec is not None:
                t.status = rec.status
                t.steward = rec.actor
                t.note = rec.note
                t.updated_at = rec.updated_at

        if filt.status is not None:
            terms = [t for t in terms if t.status == filt.status]

        terms.sort(key=lambda t: (t.kind, t.label.lower()))
        return terms

    async def get_term(self, term_iri: str) -> GlossaryTerm | None:
        terms = await self.list_terms()
        for t in terms:
            if t.iri == term_iri:
                return t
        return None

    async def set_status(
        self,
        *,
        term_iri: str,
        status: GlossaryStatus,
        actor: str,
        role: str | None = None,
        note: str | None = None,
    ) -> GlossaryTerm | None:
        rec = await self._repo.upsert(
            term_iri=term_iri, status=status, actor=actor, note=note
        )
        if self._prov is not None:
            try:
                await self._prov.record(
                    type="glossary.status",
                    target_iri=term_iri,
                    actor=actor,
                    role=role,
                    payload={"status": status.value, "note": note},
                )
            except Exception as exc:  # pragma: no cover — prov is best-effort
                log.warning("glossary.prov_failed %s", exc)
        term = await self.get_term(term_iri)
        if term is not None:
            term.status = rec.status
            term.steward = rec.actor
            term.note = rec.note
            term.updated_at = rec.updated_at
        return term

    async def export_csv(self, filters: GlossaryFilters | None = None) -> str:
        terms = await self.list_terms(filters)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "iri",
                "kind",
                "ontology",
                "label",
                "definition",
                "pref_labels",
                "alt_labels",
                "status",
                "steward",
                "note",
                "updated_at",
            ]
        )
        for t in terms:
            writer.writerow(
                [
                    t.iri,
                    t.kind,
                    t.ontology_slug,
                    t.label,
                    t.definition or "",
                    " | ".join(t.pref_labels),
                    " | ".join(t.alt_labels),
                    t.status.value,
                    t.steward or "",
                    t.note or "",
                    t.updated_at or "",
                ]
            )
        return buf.getvalue()


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(v) for v in value if v]
    return []


def _local_name(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[-1]
    return iri.rsplit("/", 1)[-1] or iri
