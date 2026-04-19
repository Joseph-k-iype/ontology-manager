"""Phase 5 — nl2cypher LangGraph agent with a stub LLM.

Exercises the whole StateGraph (load_schema → generate → validate → execute →
format) without burning API tokens. The LLM is replaced by a lookup table
keyed on message content substrings.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from app.agents.nl2cypher import NL2CypherAgent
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
from app.falkor.client import FalkorClient
from app.llm.schema_context import SchemaContextBuilder
from app.ontology.service import OntologyService
from app.query import CypherExecutor


@dataclass
class _StubResult:
    content: str
    model: str = "stub"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None


class StubLLM:
    """Returns canned Cypher for specific prompt keywords."""

    def __init__(self, mapping: dict[str, list[str]]) -> None:
        # mapping: {key_substring: [answer1, answer2, …]}
        self._mapping = mapping
        self.calls: list[list[dict[str, Any]]] = []

    async def chat(self, agent, messages, tools=None, temperature=None, max_tokens=None):  # noqa: ARG002
        self.calls.append(messages)
        joined = "\n".join(
            m.get("content", "") if isinstance(m.get("content"), str) else ""
            for m in messages
        )
        for key, answers in self._mapping.items():
            if key in joined:
                idx = sum(1 for c in self.calls if _calls_with(c, key)) - 1
                idx = min(idx, len(answers) - 1)
                return _StubResult(content=answers[idx])
        return _StubResult(content="MATCH (c:Class) RETURN c.iri")


def _calls_with(messages: list[dict[str, Any]], key: str) -> bool:
    return any(
        key in (m.get("content") if isinstance(m.get("content"), str) else "")
        for m in messages
    )


def _config() -> AppConfig:
    return AppConfig(
        llm=LLMConfig(
            agents={
                "nl2cypher": AgentConfig(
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
                deny_patterns=[
                    r"\bCREATE\b",
                    r"\bMERGE\b",
                    r"\bDELETE\b",
                    r"\bSET\b",
                    r"\bREMOVE\b",
                    r"\bDROP\b",
                ],
            )
        ),
        reasoner=ReasonerConfig(),
    )


@pytest_asyncio.fixture
async def agent_ctx(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.sqlite"
        onto = OntologyService(falkor_client, db)
        await onto.init_db()
        slug = "nl2c-test"
        await falkor_client.drop_graph(f"onto:{slug}")
        await onto.create(slug=slug, role="spoke")
        await onto.upsert_class(
            slug,
            iri="https://ex/Animal",
            labels=[{"value": "Animal", "lang": "en"}],
        )
        await onto.upsert_class(
            slug,
            iri="https://ex/Dog",
            labels=[{"value": "Dog", "lang": "en"}],
            parents=["https://ex/Animal"],
        )
        schema_builder = SchemaContextBuilder(falkor=falkor_client, ontology=onto)
        executor = CypherExecutor(falkor=falkor_client)

        def build(stub: StubLLM) -> NL2CypherAgent:
            return NL2CypherAgent(
                config=_config(),
                llm=stub,  # type: ignore[arg-type]
                ontology=onto,
                schema_builder=schema_builder,
                executor=executor,
            )

        yield slug, onto, build


@pytest.mark.asyncio
async def test_happy_path(agent_ctx) -> None:
    slug, _onto, build = agent_ctx
    stub = StubLLM({"list all classes": ["MATCH (c:Class) RETURN c.iri"]})
    agent = build(stub)
    result = await agent.run(slug, "list all classes and return their iris")
    assert result.error is None, result
    assert result.row_count == 2
    assert result.cypher and "LIMIT 100" in result.cypher
    assert "Returned 2 row" in result.explanation


@pytest.mark.asyncio
async def test_rejects_then_retries_then_succeeds(agent_ctx) -> None:
    slug, _onto, build = agent_ctx
    # First answer writes → rejected. Second answer is a clean read.
    stub = StubLLM(
        {
            "list all classes": [
                "CREATE (x:Class {iri: 'evil'})",
                "MATCH (c:Class) RETURN c.iri",
            ],
            # The retry prompt routes through the 'fix' system message:
            "rejected by the safety validator": [
                "MATCH (c:Class) RETURN c.iri",
            ],
        }
    )
    agent = build(stub)
    result = await agent.run(slug, "list all classes")
    assert result.error is None, result
    assert result.row_count == 2
    assert result.attempts == 1


@pytest.mark.asyncio
async def test_hard_fails_after_retries(agent_ctx) -> None:
    slug, _onto, build = agent_ctx
    stub = StubLLM(
        {
            "list all classes": [
                "CREATE (x:Class)",
                "CREATE (y:Class)",
                "CREATE (z:Class)",
            ],
            "rejected by the safety validator": [
                "CREATE (a:Class)",
                "CREATE (b:Class)",
                "CREATE (c:Class)",
            ],
        }
    )
    agent = build(stub)
    result = await agent.run(slug, "list all classes")
    assert result.error is not None
    assert "disallowed pattern" in result.error
    assert result.row_count == 0
