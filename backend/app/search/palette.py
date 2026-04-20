"""Keyword search across every ontology, feeding the ⌘K command palette.

Lightweight by design: we scan each ontology graph once per query and
rank by a simple (label-hit, definition-hit) heuristic. Works without
embeddings — Phase 6 embeddings can layer on later via the same
result schema. The palette is not meant to be exhaustive; it's for
"I know it exists, get me there in one keystroke."
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService


@dataclass
class PaletteHit:
    kind: str  # class | concept | individual | ontology
    ontology_slug: str | None
    iri: str
    label: str
    subtitle: str | None
    score: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "ontologySlug": self.ontology_slug,
            "iri": self.iri,
            "label": self.label,
            "subtitle": self.subtitle,
            "score": self.score,
        }


def _match_score(query: str, label: str | None, definition: str | None) -> float:
    """Small hand-rolled relevance score; higher is better."""

    q = query.strip().lower()
    if not q:
        return 0.0
    label_l = (label or "").lower()
    def_l = (definition or "").lower()
    score = 0.0
    if label_l == q:
        score += 4.0
    elif label_l.startswith(q):
        score += 2.5
    elif q in label_l:
        score += 1.5
    if q in def_l:
        score += 0.5
    return score


class PaletteService:
    """Scans ontology graphs + ontology metadata and returns ranked hits."""

    def __init__(
        self,
        *,
        falkor: FalkorClient,
        ontology: OntologyService,
    ) -> None:
        self._falkor = falkor
        self._ontology = ontology

    async def search(self, query: str, *, limit: int = 20) -> list[PaletteHit]:
        q = (query or "").strip()
        if not q:
            return []
        q_low = q.lower()
        hits: list[PaletteHit] = []

        # Ontology name hits — cheap.
        onts = await self._ontology.list()
        for o in onts:
            ont_label = getattr(o, "label", None) or getattr(o, "name", None) or o.slug
            role = _role_str(getattr(o, "role", None))
            description = getattr(o, "description", None)
            if q_low in str(ont_label).lower() or q_low in (o.slug or "").lower():
                hits.append(
                    PaletteHit(
                        kind="ontology",
                        ontology_slug=o.slug,
                        iri=o.graph_key(),
                        label=str(ont_label),
                        subtitle=role,
                        score=_match_score(q, str(ont_label), description),
                    )
                )

        # Per-ontology: classes, concepts, individuals.
        for o in onts:
            try:
                rows = await self._falkor.query(
                    o.graph_key(),
                    """
                    MATCH (n)
                    WHERE (n:Class OR n:Concept OR n:Individual)
                      AND (
                        toLower(coalesce(n.label, '')) CONTAINS $q
                        OR toLower(coalesce(n.definition, '')) CONTAINS $q
                        OR toLower(coalesce(n.iri, '')) CONTAINS $q
                      )
                    RETURN n.iri AS iri,
                           n.label AS label,
                           n.definition AS definition,
                           labels(n) AS labels
                    LIMIT 30
                    """,
                    {"q": q_low},
                )
            except Exception:  # pragma: no cover - best-effort
                continue
            for r in rows:
                labels = r.get("labels") or []
                kind = (
                    "class" if "Class" in labels
                    else "concept" if "Concept" in labels
                    else "individual" if "Individual" in labels
                    else "other"
                )
                label = r.get("label") or _local_name(r["iri"])
                hits.append(
                    PaletteHit(
                        kind=kind,
                        ontology_slug=o.slug,
                        iri=r["iri"],
                        label=label,
                        subtitle=o.slug,
                        score=_match_score(q, label, r.get("definition")),
                    )
                )

        # Rank, dedupe on iri, cap to limit.
        seen: set[str] = set()
        hits.sort(key=lambda h: (-h.score, h.label.lower()))
        out: list[PaletteHit] = []
        for h in hits:
            if h.iri in seen:
                continue
            seen.add(h.iri)
            out.append(h)
            if len(out) >= limit:
                break
        return out


def _role_str(role: Any) -> str:
    if role is None:
        return ""
    value = getattr(role, "value", None)
    return str(value) if value is not None else str(role)


def _local_name(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[-1]
    return iri.rsplit("/", 1)[-1] or iri
