"""alignment_rerank LangGraph agent.

Flow:

    START
      → build_prompt   (formats spoke class + shortlist as the user turn)
      → call_llm       (LLM chat, temperature 0)
      → parse_and_filter (JSON; drop any IRI not in the shortlist)
    END

The LLM receives a deterministic top-N shortlist produced by the
embedding service. It can re-order, truncate, and add a one-sentence
justification per row — but it cannot introduce new candidates. The
`parse_and_filter` node enforces that invariant; anything outside the
shortlist is silently dropped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.config import AppConfig
from app.core.logging import get_logger
from app.llm.client import LLMClient

log = get_logger(__name__)


@dataclass
class RerankCandidate:
    iri: str
    label: str | None
    score: float
    justification: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "iri": self.iri,
            "label": self.label,
            "score": self.score,
            "justification": self.justification,
        }


@dataclass
class RerankResult:
    source_iri: str
    source_label: str | None
    ranked: list[RerankCandidate] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "sourceIri": self.source_iri,
            "sourceLabel": self.source_label,
            "ranked": [c.to_dict() for c in self.ranked],
            "error": self.error,
        }


class RerankState(TypedDict, total=False):
    source_iri: str
    source_label: str | None
    shortlist: list[dict[str, Any]]
    top_k: int
    prompt_messages: list[dict[str, Any]]
    llm_content: str
    ranked: list[RerankCandidate]
    last_error: str


class AlignmentRerankAgent:
    def __init__(self, config: AppConfig, llm: LLMClient) -> None:
        self._config = config
        self._llm = llm
        self._graph = self._build_graph()

    def _build_graph(self):
        g: StateGraph = StateGraph(RerankState)
        g.add_node("build_prompt", self._build_prompt)
        g.add_node("call_llm", self._call_llm)
        g.add_node("parse_and_filter", self._parse_and_filter)
        g.add_edge(START, "build_prompt")
        g.add_edge("build_prompt", "call_llm")
        g.add_edge("call_llm", "parse_and_filter")
        g.add_edge("parse_and_filter", END)
        return g.compile()

    async def run(
        self,
        *,
        source_iri: str,
        source_label: str | None,
        shortlist: list[dict[str, Any]],
        top_k: int = 10,
    ) -> RerankResult:
        if not shortlist:
            return RerankResult(source_iri=source_iri, source_label=source_label, ranked=[])

        final = await self._graph.ainvoke(
            {
                "source_iri": source_iri,
                "source_label": source_label,
                "shortlist": shortlist,
                "top_k": top_k,
            }
        )
        return RerankResult(
            source_iri=source_iri,
            source_label=source_label,
            ranked=final.get("ranked", []) or [],
            error=final.get("last_error") or None,
        )

    # ---- nodes -----------------------------------------------------------

    async def _build_prompt(self, state: RerankState) -> RerankState:
        shortlist = state["shortlist"]
        src_iri = state["source_iri"]
        src_label = state.get("source_label") or ""
        candidates_block = "\n".join(
            f"- iri: {c['iri']}  label: {c.get('label') or ''}  score: {float(c.get('score', 0.0)):.4f}"
            for c in shortlist
        )
        system = (
            "You are an expert ontology alignment reviewer. You are given a "
            "source class (from a spoke ontology) and a shortlist of "
            "candidate hub classes, already scored by embedding similarity. "
            "Your job: pick the best matches, re-rank them, and write a "
            "one-sentence justification for each.\n\n"
            "RULES:\n"
            "1. You MUST only use IRIs that appear verbatim in the shortlist.\n"
            "2. Do NOT invent new IRIs. Do NOT guess.\n"
            "3. Return JSON only — an array of objects with keys "
            "`iri`, `score` (0-1), `justification` (one sentence).\n"
            "4. Return no more than the requested top-K.\n"
            "5. If no candidate is a reasonable match, return an empty array `[]`.\n"
        )
        user = (
            f"Source class IRI: {src_iri}\n"
            f"Source class label: {src_label}\n"
            f"Requested top-K: {state.get('top_k', 10)}\n\n"
            f"Shortlist candidates:\n{candidates_block}\n\n"
            "Return JSON array only."
        )
        return {
            "prompt_messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ]
        }

    async def _call_llm(self, state: RerankState) -> RerankState:
        try:
            result = await self._llm.chat(
                "alignment_rerank", state["prompt_messages"]
            )
            return {"llm_content": result.content}
        except Exception as exc:  # noqa: BLE001 — LLM errors surface as soft failure
            log.warning("alignment_rerank.llm_failed", err=str(exc))
            return {"llm_content": "", "last_error": f"llm call failed: {exc}"}

    async def _parse_and_filter(self, state: RerankState) -> RerankState:
        content = state.get("llm_content") or ""
        shortlist = state["shortlist"]
        by_iri = {c["iri"]: c for c in shortlist}
        top_k = int(state.get("top_k", 10))

        parsed = _extract_json_array(content)
        if parsed is None:
            # Graceful degradation: fall back to the embedding order.
            log.info("alignment_rerank.parse_failed", content_preview=content[:200])
            ranked = [
                RerankCandidate(
                    iri=c["iri"],
                    label=c.get("label"),
                    score=float(c.get("score", 0.0)),
                    justification="(rerank unavailable — embedding score only)",
                )
                for c in shortlist[:top_k]
            ]
            err = state.get("last_error") or "rerank parse failed"
            return {"ranked": ranked, "last_error": err}

        ranked: list[RerankCandidate] = []
        seen: set[str] = set()
        for row in parsed:
            if not isinstance(row, dict):
                continue
            iri = row.get("iri")
            if not isinstance(iri, str) or iri in seen:
                continue
            base = by_iri.get(iri)
            if base is None:
                # Hard rule: drop anything the LLM invented.
                continue
            seen.add(iri)
            try:
                score = float(row.get("score", base.get("score", 0.0)))
            except (TypeError, ValueError):
                score = float(base.get("score", 0.0))
            justification = str(row.get("justification") or "").strip()
            ranked.append(
                RerankCandidate(
                    iri=iri,
                    label=base.get("label"),
                    score=score,
                    justification=justification,
                )
            )
            if len(ranked) >= top_k:
                break

        return {"ranked": ranked, "last_error": ""}


_JSON_ARRAY_RE = re.compile(r"\[.*\]", re.DOTALL)
_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$", re.MULTILINE)


def _extract_json_array(text: str) -> list[Any] | None:
    cleaned = _FENCE_RE.sub("", text).strip()
    if not cleaned:
        return None
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            return parsed
    except json.JSONDecodeError:
        pass
    m = _JSON_ARRAY_RE.search(cleaned)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, list) else None
