"""Unit tests for the ⌘K palette scoring + ranking.

The FalkorDB-talking part of `PaletteService` is exercised in
integration tests. Here we pin the deterministic scoring heuristic
(`_match_score`) and the dedupe-then-rank behavior of `search()`
with a stubbed ontology + falkor client.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from app.search.palette import PaletteHit, PaletteService, _local_name, _match_score


# ---------- _match_score ----------


def test_match_score_exact_label_wins() -> None:
    assert _match_score("Patient", "Patient", None) > _match_score(
        "Patient", "Patient record", None
    )


def test_match_score_prefix_beats_contains() -> None:
    prefix = _match_score("pati", "Patient", None)
    contains = _match_score("tient", "Patient", None)
    assert prefix > contains > 0


def test_match_score_definition_bonus() -> None:
    base = _match_score("hypertension", "Condition", None)
    with_def = _match_score(
        "hypertension", "Condition", "A chronic hypertension diagnosis."
    )
    assert with_def > base
    assert with_def - base == pytest.approx(0.5)


def test_match_score_empty_query_is_zero() -> None:
    assert _match_score("", "whatever", "whatever") == 0.0


# ---------- _local_name ----------


def test_local_name_hash() -> None:
    assert _local_name("http://example.com/onto#Patient") == "Patient"


def test_local_name_slash() -> None:
    assert _local_name("https://example.com/ds/patients/p-1") == "p-1"


# ---------- search() plumbing ----------


@dataclass
class _Stats:
    classes: int = 0
    object_properties: int = 0
    datatype_properties: int = 0
    individuals: int = 0


@dataclass
class _Role:
    value: str = "spoke"


@dataclass
class _Ontology:
    slug: str
    name: str | None = None
    description: str | None = None
    role: _Role = field(default_factory=_Role)
    stats: _Stats = field(default_factory=_Stats)

    def graph_key(self) -> str:
        return f"onto:{self.slug}"


class _FakeOntology:
    def __init__(self, items: list[_Ontology]) -> None:
        self._items = items

    async def list(self) -> list[_Ontology]:
        return self._items


class _FakeFalkor:
    def __init__(self, by_graph: dict[str, list[dict]]) -> None:
        self._by_graph = by_graph
        self.calls: list[tuple[str, str, dict]] = []

    async def query(self, graph: str, cypher: str, params: dict) -> list[dict]:
        self.calls.append((graph, cypher, params))
        return self._by_graph.get(graph, [])


@pytest.mark.asyncio
async def test_search_returns_empty_on_blank_query() -> None:
    svc = PaletteService(
        falkor=_FakeFalkor({}),
        ontology=_FakeOntology([_Ontology(slug="clinical", name="Clinical care")]),
    )
    assert await svc.search("   ") == []


@pytest.mark.asyncio
async def test_search_ranks_exact_label_above_contains_and_dedupes_by_iri() -> None:
    ont = _Ontology(slug="clinical", name="Clinical care")
    falkor = _FakeFalkor(
        {
            "onto:clinical": [
                {
                    "iri": "ex:Patient",
                    "label": "Patient",
                    "definition": "A person under care.",
                    "labels": ["Class"],
                },
                {
                    "iri": "ex:Outpatient",
                    "label": "Outpatient",
                    "definition": None,
                    "labels": ["Class"],
                },
                # Duplicate iri from a second match path must not appear twice.
                {
                    "iri": "ex:Patient",
                    "label": "Patient",
                    "definition": None,
                    "labels": ["Class"],
                },
            ]
        }
    )
    svc = PaletteService(falkor=falkor, ontology=_FakeOntology([ont]))
    hits = await svc.search("patient")
    iris = [h.iri for h in hits]
    assert iris.count("ex:Patient") == 1
    # Exact-match label comes before substring match.
    assert iris.index("ex:Patient") < iris.index("ex:Outpatient")


@pytest.mark.asyncio
async def test_search_emits_ontology_hit_for_matching_name() -> None:
    ont = _Ontology(slug="clinical-care", name="Clinical care")
    svc = PaletteService(
        falkor=_FakeFalkor({}),
        ontology=_FakeOntology([ont]),
    )
    hits = await svc.search("clinical")
    kinds = [h.kind for h in hits]
    assert "ontology" in kinds


@pytest.mark.asyncio
async def test_search_tolerates_falkor_errors_per_graph() -> None:
    class _FlakyFalkor:
        async def query(self, graph: str, cypher: str, params: dict) -> list[dict]:
            raise RuntimeError("graph missing")

    svc = PaletteService(
        falkor=_FlakyFalkor(),
        ontology=_FakeOntology([_Ontology(slug="clinical", name="Clinical care")]),
    )
    # Name hit survives even when the per-graph scan blows up.
    hits = await svc.search("clinical")
    assert any(h.kind == "ontology" for h in hits)


@pytest.mark.asyncio
async def test_search_respects_limit() -> None:
    ont = _Ontology(slug="big", name="Big")
    rows = [
        {"iri": f"ex:c{i}", "label": f"clinical term {i}", "definition": None, "labels": ["Class"]}
        for i in range(30)
    ]
    svc = PaletteService(
        falkor=_FakeFalkor({"onto:big": rows}),
        ontology=_FakeOntology([ont]),
    )
    hits = await svc.search("clinical", limit=5)
    assert len(hits) == 5
