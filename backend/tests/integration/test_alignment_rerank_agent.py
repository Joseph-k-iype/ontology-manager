"""alignment_rerank LangGraph agent with a stub LLM.

Asserts the invariant: the agent cannot introduce candidates outside
the deterministic shortlist, regardless of what the LLM says.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from app.agents.alignment_rerank import AlignmentRerankAgent
from app.config import (
    AgentConfig,
    AppConfig,
    EmbeddingsConfig,
    GuardrailsConfig,
    LLMConfig,
    NL2CypherGuardrails,
    ProviderConfig,
    ReasonerConfig,
)


@dataclass
class _StubResult:
    content: str
    model: str = "stub"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None


class StubLLM:
    def __init__(self, content: str) -> None:
        self._content = content
        self.calls: list[list[dict[str, Any]]] = []

    async def chat(self, agent, messages, tools=None, temperature=None, max_tokens=None):  # noqa: ARG002
        self.calls.append(messages)
        return _StubResult(content=self._content)


def _config() -> AppConfig:
    return AppConfig(
        llm=LLMConfig(
            agents={
                "alignment_rerank": AgentConfig(
                    model="stub/stub", temperature=0.0, max_tokens=512
                )
            },
            providers={"stub": ProviderConfig()},
        ),
        embeddings=EmbeddingsConfig(),
        guardrails=GuardrailsConfig(
            nl2cypher=NL2CypherGuardrails(
                max_cypher_retries=2,
                query_timeout_seconds=5,
                default_limit=100,
                read_only=True,
                deny_patterns=[],
            )
        ),
        reasoner=ReasonerConfig(),
    )


_SHORTLIST = [
    {"iri": "https://hub/Animal", "label": "Animal", "score": 0.91},
    {"iri": "https://hub/Organism", "label": "Organism", "score": 0.84},
    {"iri": "https://hub/Entity", "label": "Entity", "score": 0.72},
]


@pytest.mark.asyncio
async def test_happy_path_respects_shortlist() -> None:
    stub = StubLLM(
        content=(
            '[{"iri": "https://hub/Animal", "score": 0.95, '
            '"justification": "Same biological kind."},'
            '{"iri": "https://hub/Organism", "score": 0.80, '
            '"justification": "Broader biological category."}]'
        )
    )
    agent = AlignmentRerankAgent(config=_config(), llm=stub)  # type: ignore[arg-type]
    result = await agent.run(
        source_iri="https://spoke/Dog",
        source_label="Dog",
        shortlist=_SHORTLIST,
        top_k=3,
    )
    assert result.error is None
    assert [c.iri for c in result.ranked] == [
        "https://hub/Animal",
        "https://hub/Organism",
    ]
    assert "biological" in result.ranked[0].justification


@pytest.mark.asyncio
async def test_drops_invented_iris() -> None:
    # LLM hallucinates an IRI that is NOT in the shortlist — must be dropped.
    stub = StubLLM(
        content=(
            '[{"iri": "https://hub/INVENTED", "score": 0.99, "justification": "hallucinated"},'
            '{"iri": "https://hub/Animal", "score": 0.90, "justification": "real match"}]'
        )
    )
    agent = AlignmentRerankAgent(config=_config(), llm=stub)  # type: ignore[arg-type]
    result = await agent.run(
        source_iri="https://spoke/Dog",
        source_label="Dog",
        shortlist=_SHORTLIST,
        top_k=5,
    )
    assert result.error is None
    iris = [c.iri for c in result.ranked]
    assert "https://hub/INVENTED" not in iris
    assert iris == ["https://hub/Animal"]


@pytest.mark.asyncio
async def test_unparseable_llm_falls_back_to_shortlist() -> None:
    stub = StubLLM(content="I cannot comply. Here is prose instead.")
    agent = AlignmentRerankAgent(config=_config(), llm=stub)  # type: ignore[arg-type]
    result = await agent.run(
        source_iri="https://spoke/Dog",
        source_label="Dog",
        shortlist=_SHORTLIST,
        top_k=2,
    )
    # Graceful degradation: return top-K from shortlist, mark error.
    assert result.error is not None
    assert [c.iri for c in result.ranked] == [
        "https://hub/Animal",
        "https://hub/Organism",
    ]


@pytest.mark.asyncio
async def test_fenced_json_is_tolerated() -> None:
    stub = StubLLM(
        content=(
            "```json\n"
            '[{"iri": "https://hub/Entity", "score": 0.5, "justification": "fallback"}]\n'
            "```"
        )
    )
    agent = AlignmentRerankAgent(config=_config(), llm=stub)  # type: ignore[arg-type]
    result = await agent.run(
        source_iri="https://spoke/Dog",
        source_label="Dog",
        shortlist=_SHORTLIST,
        top_k=1,
    )
    assert result.error is None
    assert [c.iri for c in result.ranked] == ["https://hub/Entity"]


@pytest.mark.asyncio
async def test_empty_shortlist_short_circuits() -> None:
    stub = StubLLM(content='[{"iri":"anything"}]')
    agent = AlignmentRerankAgent(config=_config(), llm=stub)  # type: ignore[arg-type]
    result = await agent.run(
        source_iri="https://spoke/Dog",
        source_label="Dog",
        shortlist=[],
        top_k=10,
    )
    assert result.error is None
    assert result.ranked == []
    assert stub.calls == []  # did not call the LLM
