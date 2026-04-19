"""Phase 6 — alignment repo + suggester end-to-end.

Covers:
- Repo upsert / list / status change / delete round-trip in the
  dedicated `alignment` FalkorDB graph.
- Suggester: seed two ontologies with class labels, stub the LLM embed
  + chat calls, check we get a bounded top-K drawn only from the hub
  shortlist.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from app.agents.alignment_rerank import AlignmentRerankAgent
from app.alignment.repo import ALIGNMENT_GRAPH, AlignmentRepo
from app.alignment.suggester import AlignmentSuggester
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
from app.embedding.service import EmbeddingService
from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService


@dataclass
class _StubResult:
    content: str
    model: str = "stub"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None


class StubLLM:
    """Deterministic embedder — identical label → identical vector.

    Chat returns a canned JSON rerank that respects any shortlist.
    """

    def __init__(self) -> None:
        self._dim = 8
        self.chat_reply: str = "[]"
        self.chat_calls: list[list[dict[str, Any]]] = []
        self._config = _config()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for t in texts:
            # Embed text into 8D via character bucketing — reproducible.
            vec = [0.0] * self._dim
            for ch in t.lower():
                vec[ord(ch) % self._dim] += 1.0
            norm = sum(v * v for v in vec) ** 0.5 or 1.0
            out.append([v / norm for v in vec])
        return out

    async def chat(self, agent, messages, tools=None, temperature=None, max_tokens=None):  # noqa: ARG002
        self.chat_calls.append(messages)
        return _StubResult(content=self.chat_reply)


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
        embeddings=EmbeddingsConfig(dimensions=8, batch_size=32),
        guardrails=GuardrailsConfig(
            nl2cypher=NL2CypherGuardrails(
                max_cypher_retries=1,
                query_timeout_seconds=5,
                default_limit=50,
                read_only=True,
                deny_patterns=[],
            )
        ),
        reasoner=ReasonerConfig(),
    )


@pytest_asyncio.fixture
async def ctx(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.sqlite"
        onto = OntologyService(falkor_client, db)
        await onto.init_db()

        await falkor_client.drop_graph(ALIGNMENT_GRAPH)
        await falkor_client.drop_graph("onto:spoke-test")
        await falkor_client.drop_graph("onto:hub-test")

        await onto.create(slug="hub-test", role="hub")
        await onto.create(slug="spoke-test", role="spoke", hub_slug="hub-test")

        # Hub: three biology classes.
        for iri, label in [
            ("https://hub/Animal", "Animal"),
            ("https://hub/Organism", "Organism"),
            ("https://hub/Event", "Event"),
        ]:
            await onto.upsert_class(
                "hub-test",
                iri=iri,
                labels=[{"value": label, "lang": "en"}],
            )

        # Spoke: one class that should match Animal best.
        await onto.upsert_class(
            "spoke-test",
            iri="https://spoke/Dog",
            labels=[{"value": "Animal", "lang": "en"}],
        )

        stub = StubLLM()
        embedding = EmbeddingService(falkor=falkor_client, ontology=onto, llm=stub)  # type: ignore[arg-type]
        rerank = AlignmentRerankAgent(config=_config(), llm=stub)  # type: ignore[arg-type]
        suggester = AlignmentSuggester(ontology=onto, embedding=embedding, rerank=rerank)
        repo = AlignmentRepo(falkor=falkor_client)
        yield onto, embedding, rerank, suggester, repo, stub, falkor_client


@pytest.mark.asyncio
async def test_repo_upsert_list_status_delete(ctx) -> None:
    _, _, _, _, repo, _, falkor_client = ctx
    a = await repo.upsert(
        source_slug="spoke-test",
        source_iri="https://spoke/Dog",
        target_slug="hub-test",
        target_iri="https://hub/Animal",
        kind="exactMatch",
        status="suggested",
        confidence=0.9,
        justification="because the label matches",
    )
    assert a.id
    assert a.status == "suggested"

    # Idempotent upsert — same coordinates → same id, updated fields.
    a2 = await repo.upsert(
        source_slug="spoke-test",
        source_iri="https://spoke/Dog",
        target_slug="hub-test",
        target_iri="https://hub/Animal",
        kind="exactMatch",
        status="accepted",
        confidence=0.95,
        asserted_by="alice",
    )
    assert a2.id == a.id
    assert a2.status == "accepted"
    assert a2.asserted_by == "alice"

    rows = await repo.list_for_pair(source_slug="spoke-test", target_slug="hub-test")
    assert len(rows) == 1

    a3 = await repo.set_status(a.id, "rejected", asserted_by="bob")
    assert a3.status == "rejected"
    assert a3.asserted_by == "bob"

    await repo.delete(a.id)
    rows = await repo.list_for_pair(source_slug="spoke-test", target_slug="hub-test")
    assert rows == []


@pytest.mark.asyncio
async def test_suggester_constrains_to_shortlist(ctx) -> None:
    onto, embedding, rerank, suggester, _repo, stub, _falkor = ctx
    # Embed classes on both sides.
    await embedding.embed_classes("hub-test")
    await embedding.embed_classes("spoke-test")

    # Even if the LLM hallucinates a non-shortlist IRI, it must be dropped.
    stub.chat_reply = (
        '[{"iri":"https://hub/HALLUCINATED","score":0.99,"justification":"bogus"},'
        '{"iri":"https://hub/Animal","score":0.9,"justification":"label match"}]'
    )
    result = await suggester.suggest_for_class(
        source_slug="spoke-test",
        target_slug="hub-test",
        source_iri="https://spoke/Dog",
        shortlist_k=3,
        top_k=5,
    )
    iris = [c.iri for c in result.candidates]
    assert "https://hub/HALLUCINATED" not in iris
    assert "https://hub/Animal" in iris
    # Top pick should be the biology label, not "Event".
    assert result.candidates[0].iri == "https://hub/Animal"


@pytest.mark.asyncio
async def test_suggester_for_spoke(ctx) -> None:
    _, embedding, _, suggester, _, stub, _ = ctx
    await embedding.embed_classes("hub-test")
    await embedding.embed_classes("spoke-test")
    stub.chat_reply = '[{"iri":"https://hub/Animal","score":0.9,"justification":"label match"}]'
    rows = await suggester.suggest_for_spoke(
        source_slug="spoke-test",
        target_slug="hub-test",
        limit=5,
        shortlist_k=3,
        top_k=1,
    )
    assert len(rows) == 1
    assert rows[0].source_iri == "https://spoke/Dog"
    assert rows[0].candidates[0].iri == "https://hub/Animal"
