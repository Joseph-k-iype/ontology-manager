"""Class/concept embeddings + HNSW retrieval.

Each Class / Concept node carries:
  - `embedding`     : list[float]        (N-dim vector)
  - `embeddingModel`: str                (e.g. "openai/text-embedding-3-large")
  - `embeddingHash` : str                (sha1 of the text that was embedded)

We re-embed only when the label / definition text changes — `embeddingHash`
gates recompute. Similarity search uses FalkorDB's HNSW index where
available, with a brute-force Python fallback.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from app.core.logging import get_logger
from app.falkor.client import FalkorClient
from app.llm.client import LLMClient
from app.ontology.service import OntologyService

log = get_logger(__name__)


@dataclass
class EmbedSummary:
    slug: str
    classes_total: int
    classes_embedded: int
    classes_skipped: int
    model: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "classesTotal": self.classes_total,
            "classesEmbedded": self.classes_embedded,
            "classesSkipped": self.classes_skipped,
            "model": self.model,
        }


class EmbeddingService:
    def __init__(
        self,
        falkor: FalkorClient,
        ontology: OntologyService,
        llm: LLMClient,
    ) -> None:
        self._falkor = falkor
        self._ontology = ontology
        self._llm = llm

    # ---- public API ------------------------------------------------------

    async def ensure_index(self, graph_key: str) -> None:
        """Try to create an HNSW vector index; swallow if unsupported."""
        dim = self._llm._config.embeddings.dimensions
        try:
            await self._falkor.query(
                graph_key,
                f"CREATE VECTOR INDEX FOR (c:Class) ON (c.embedding) "
                f"OPTIONS {{ dimension: {dim}, similarityFunction: 'cosine' }}",
            )
        except Exception as exc:
            msg = str(exc).lower()
            if "already" not in msg and "exist" not in msg:
                log.debug("vector_index.unsupported", graph=graph_key, err=str(exc))

    async def embed_classes(self, slug: str) -> EmbedSummary:
        ont = await self._ontology.get_by_slug(slug)
        rows = await self._falkor.query(
            ont.graph_key(),
            "MATCH (c:Class) RETURN c.iri AS iri, c.label AS label, "
            "c.definitionsJson AS definitions, c.commentsJson AS comments, "
            "c.embeddingHash AS hash",
        )
        pending: list[tuple[str, str, str]] = []  # iri, text, new_hash
        skipped = 0
        for r in rows:
            text = self._text_of(r)
            if not text:
                continue
            new_hash = hashlib.sha1(text.encode("utf-8")).hexdigest()
            if r.get("hash") == new_hash:
                skipped += 1
                continue
            pending.append((r["iri"], text, new_hash))

        embedded = 0
        if pending:
            vectors = await self._llm.embed([t for _, t, _ in pending])
            await self.ensure_index(ont.graph_key())
            for (iri, _text, new_hash), vec in zip(pending, vectors, strict=True):
                await self._falkor.query(
                    ont.graph_key(),
                    "MATCH (c:Class {iri: $iri}) "
                    "SET c.embedding = vecf32($vec), "
                    "    c.embeddingModel = $model, "
                    "    c.embeddingHash = $hash",
                    {
                        "iri": iri,
                        "vec": vec,
                        "model": self._llm._config.embeddings.model,
                        "hash": new_hash,
                    },
                )
                embedded += 1

        return EmbedSummary(
            slug=slug,
            classes_total=len(rows),
            classes_embedded=embedded,
            classes_skipped=skipped,
            model=self._llm._config.embeddings.model,
        )

    async def top_k_similar_classes(
        self,
        source_graph: str,
        target_graph: str,
        source_iri: str,
        k: int = 20,
    ) -> list[dict[str, Any]]:
        """Return top-K hub (target) classes closest to a spoke (source) class."""
        source_rows = await self._falkor.query(
            source_graph,
            "MATCH (c:Class {iri: $iri}) RETURN c.embedding AS vec, c.label AS label",
            {"iri": source_iri},
        )
        if not source_rows or source_rows[0].get("vec") is None:
            return []
        vec = list(source_rows[0]["vec"])

        # Prefer the vector index when available.
        try:
            hits = await self._falkor.query(
                target_graph,
                "CALL db.idx.vector.queryNodes('Class', 'embedding', $k, vecf32($vec)) "
                "YIELD node, score "
                "RETURN node.iri AS iri, node.label AS label, score",
                {"vec": vec, "k": int(k)},
            )
            if hits:
                return [
                    {
                        "iri": h["iri"],
                        "label": h.get("label"),
                        "score": float(h.get("score", 0.0)),
                    }
                    for h in hits
                ]
        except Exception as exc:
            log.debug(
                "vector_index.query_failed",
                graph=target_graph,
                err=str(exc),
            )

        # Brute-force fallback.
        rows = await self._falkor.query(
            target_graph,
            "MATCH (c:Class) WHERE c.embedding IS NOT NULL "
            "RETURN c.iri AS iri, c.label AS label, c.embedding AS vec",
        )
        scored: list[dict[str, Any]] = []
        for r in rows:
            cand_vec = list(r.get("vec") or [])
            if not cand_vec:
                continue
            scored.append(
                {
                    "iri": r["iri"],
                    "label": r.get("label"),
                    "score": _cosine(vec, cand_vec),
                }
            )
        scored.sort(key=lambda d: d["score"], reverse=True)
        return scored[:k]

    # ---- helpers ---------------------------------------------------------

    @staticmethod
    def _text_of(row: dict[str, Any]) -> str:
        parts: list[str] = []
        if row.get("label"):
            parts.append(str(row["label"]))
        for key in ("definitions", "comments"):
            val = row.get(key)
            if isinstance(val, str) and val.startswith("["):
                try:
                    import json

                    decoded = json.loads(val)
                    for rec in decoded:
                        if isinstance(rec, dict) and rec.get("value"):
                            parts.append(str(rec["value"]))
                except Exception:
                    pass
        return " · ".join(parts).strip()


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    import math

    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
