"""Two-stage alignment suggester.

Stage 1 — deterministic shortlist: embedding top-K over a pair of
ontology graphs (`top_k_similar_classes`), labeled by FalkorDB HNSW
when available.

Stage 2 — LangGraph `alignment_rerank` agent: re-orders and writes a
one-sentence justification per candidate. The agent cannot introduce
IRIs outside the shortlist — that invariant lives in the agent's
`parse_and_filter` node.

Suggestions are not auto-persisted as alignments. The API layer
surfaces them; a human review step calls `AlignmentRepo.upsert(... status='accepted')`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.agents.alignment_rerank import AlignmentRerankAgent, RerankCandidate
from app.core.logging import get_logger
from app.embedding.service import EmbeddingService
from app.ontology.service import OntologyService

log = get_logger(__name__)


@dataclass
class SuggestionsForClass:
    source_iri: str
    source_label: str | None
    candidates: list[RerankCandidate]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sourceIri": self.source_iri,
            "sourceLabel": self.source_label,
            "candidates": [c.to_dict() for c in self.candidates],
        }


class AlignmentSuggester:
    def __init__(
        self,
        ontology: OntologyService,
        embedding: EmbeddingService,
        rerank: AlignmentRerankAgent,
    ) -> None:
        self._ontology = ontology
        self._embedding = embedding
        self._rerank = rerank

    async def suggest_for_class(
        self,
        *,
        source_slug: str,
        target_slug: str,
        source_iri: str,
        shortlist_k: int = 20,
        top_k: int = 10,
    ) -> SuggestionsForClass:
        source_ont = await self._ontology.get_by_slug(source_slug)
        target_ont = await self._ontology.get_by_slug(target_slug)

        shortlist = await self._embedding.top_k_similar_classes(
            source_graph=source_ont.graph_key(),
            target_graph=target_ont.graph_key(),
            source_iri=source_iri,
            k=shortlist_k,
        )
        if not shortlist:
            return SuggestionsForClass(source_iri=source_iri, source_label=None, candidates=[])

        source_label = await self._fetch_label(source_ont.graph_key(), source_iri)
        reranked = await self._rerank.run(
            source_iri=source_iri,
            source_label=source_label,
            shortlist=shortlist,
            top_k=top_k,
        )
        return SuggestionsForClass(
            source_iri=source_iri,
            source_label=source_label,
            candidates=reranked.ranked,
        )

    async def suggest_for_spoke(
        self,
        *,
        source_slug: str,
        target_slug: str,
        limit: int = 50,
        shortlist_k: int = 20,
        top_k: int = 10,
    ) -> list[SuggestionsForClass]:
        """Generate suggestions for every embedded class in the source (spoke) ontology."""
        source_ont = await self._ontology.get_by_slug(source_slug)
        iris = await self._list_embedded_class_iris(source_ont.graph_key(), limit)
        out: list[SuggestionsForClass] = []
        for iri in iris:
            out.append(
                await self.suggest_for_class(
                    source_slug=source_slug,
                    target_slug=target_slug,
                    source_iri=iri,
                    shortlist_k=shortlist_k,
                    top_k=top_k,
                )
            )
        return out

    # ---- helpers ---------------------------------------------------------

    async def _fetch_label(self, graph_key: str, iri: str) -> str | None:
        rows = await self._embedding._falkor.query(  # noqa: SLF001 — shared client access
            graph_key,
            "MATCH (c:Class {iri: $iri}) RETURN c.label AS label",
            {"iri": iri},
        )
        if not rows:
            return None
        label = rows[0].get("label")
        return str(label) if label is not None else None

    async def _list_embedded_class_iris(self, graph_key: str, limit: int) -> list[str]:
        rows = await self._embedding._falkor.query(  # noqa: SLF001
            graph_key,
            "MATCH (c:Class) WHERE c.embedding IS NOT NULL RETURN c.iri AS iri LIMIT $limit",
            {"limit": int(limit)},
        )
        return [r["iri"] for r in rows if r.get("iri")]
