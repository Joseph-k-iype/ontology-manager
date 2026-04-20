"""Unit tests for the business glossary.

`GlossaryRepo` is exercised against a tmp-path SQLite, and
`GlossaryService.list_terms` is exercised with a fake ontology
service + falkor client so we can pin the projection and the
steward-status overlay without spinning up a real graph.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from app.glossary import GlossaryRepo, GlossaryService, GlossaryStatus
from app.glossary.service import GlossaryFilters


# ---------- repo ----------


@pytest.mark.asyncio
async def test_repo_upsert_and_get(tmp_path: Path) -> None:
    repo = GlossaryRepo(tmp_path / "gloss.db")
    await repo.init_schema()

    rec = await repo.upsert(
        term_iri="ex:Patient",
        status=GlossaryStatus.APPROVED,
        actor="steward-a",
        note="Canonical term",
    )
    assert rec.status == GlossaryStatus.APPROVED
    assert rec.actor == "steward-a"

    got = await repo.get("ex:Patient")
    assert got is not None
    assert got.note == "Canonical term"

    # Update overwrites.
    await repo.upsert(
        term_iri="ex:Patient",
        status=GlossaryStatus.DEPRECATED,
        actor="steward-b",
        note=None,
    )
    again = await repo.get("ex:Patient")
    assert again is not None
    assert again.status == GlossaryStatus.DEPRECATED
    assert again.actor == "steward-b"
    assert again.note is None


@pytest.mark.asyncio
async def test_repo_get_many_and_delete(tmp_path: Path) -> None:
    repo = GlossaryRepo(tmp_path / "gloss.db")
    await repo.init_schema()

    await repo.upsert(
        term_iri="ex:A", status=GlossaryStatus.APPROVED, actor="s"
    )
    await repo.upsert(
        term_iri="ex:B", status=GlossaryStatus.PROPOSED, actor="s"
    )

    many = await repo.get_many(["ex:A", "ex:B", "ex:C"])
    assert set(many.keys()) == {"ex:A", "ex:B"}
    assert many["ex:A"].status == GlossaryStatus.APPROVED

    await repo.delete("ex:A")
    assert await repo.get("ex:A") is None


# ---------- service ----------


@dataclass
class _Ont:
    slug: str
    label: str = "Test"
    description: str | None = None
    role: str = "spoke"

    def graph_key(self) -> str:
        return f"onto:{self.slug}"


class _FakeOntology:
    def __init__(self, items: list[_Ont]) -> None:
        self._items = items

    async def list(self) -> list[_Ont]:
        return self._items


class _FakeFalkor:
    def __init__(self, by_graph: dict[str, list[dict]]) -> None:
        self._by_graph = by_graph

    async def query(self, graph: str, cypher: str, params: dict) -> list[dict]:
        return list(self._by_graph.get(graph, []))


@pytest.mark.asyncio
async def test_list_terms_projects_and_overlays_status(tmp_path: Path) -> None:
    repo = GlossaryRepo(tmp_path / "gloss.db")
    await repo.init_schema()
    await repo.upsert(
        term_iri="ex:Patient",
        status=GlossaryStatus.APPROVED,
        actor="steward-x",
        note="Canonical",
    )

    falkor = _FakeFalkor(
        {
            "onto:clinical": [
                {
                    "iri": "ex:Patient",
                    "label": "Patient",
                    "definition": "A person under care.",
                    "prefLabels": ["Patient"],
                    "altLabels": ["Client"],
                    "labels": ["Class"],
                },
                {
                    "iri": "ex:Encounter",
                    "label": "Encounter",
                    "definition": None,
                    "prefLabels": None,
                    "altLabels": None,
                    "labels": ["Class"],
                },
                # SKOS concept — projected as kind=concept.
                {
                    "iri": "ex:Hypertension",
                    "label": "Hypertension",
                    "definition": "Persistently high blood pressure.",
                    "prefLabels": None,
                    "altLabels": None,
                    "labels": ["Concept"],
                },
            ]
        }
    )
    svc = GlossaryService(
        falkor=falkor,
        ontology=_FakeOntology([_Ont(slug="clinical")]),
        repo=repo,
    )
    terms = await svc.list_terms()
    by_iri = {t.iri: t for t in terms}
    assert by_iri["ex:Patient"].status == GlossaryStatus.APPROVED
    assert by_iri["ex:Patient"].steward == "steward-x"
    assert by_iri["ex:Encounter"].status == GlossaryStatus.PROPOSED
    assert by_iri["ex:Hypertension"].kind == "concept"


@pytest.mark.asyncio
async def test_list_terms_filters_by_query_and_status(tmp_path: Path) -> None:
    repo = GlossaryRepo(tmp_path / "gloss.db")
    await repo.init_schema()
    await repo.upsert(
        term_iri="ex:Patient",
        status=GlossaryStatus.APPROVED,
        actor="s",
    )
    falkor = _FakeFalkor(
        {
            "onto:clinical": [
                {"iri": "ex:Patient", "label": "Patient", "definition": None, "labels": ["Class"]},
                {"iri": "ex:Drug", "label": "Drug", "definition": None, "labels": ["Class"]},
            ]
        }
    )
    svc = GlossaryService(
        falkor=falkor,
        ontology=_FakeOntology([_Ont(slug="clinical")]),
        repo=repo,
    )
    hits = await svc.list_terms(GlossaryFilters(q="pati"))
    assert [t.iri for t in hits] == ["ex:Patient"]

    approved = await svc.list_terms(GlossaryFilters(status=GlossaryStatus.APPROVED))
    assert [t.iri for t in approved] == ["ex:Patient"]


@pytest.mark.asyncio
async def test_set_status_updates_and_records_prov(tmp_path: Path) -> None:
    repo = GlossaryRepo(tmp_path / "gloss.db")
    await repo.init_schema()

    class _FakeProv:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def record(self, **kwargs: object) -> None:
            self.calls.append(kwargs)

    prov = _FakeProv()
    falkor = _FakeFalkor(
        {
            "onto:clinical": [
                {"iri": "ex:Patient", "label": "Patient", "definition": None, "labels": ["Class"]}
            ]
        }
    )
    svc = GlossaryService(
        falkor=falkor,
        ontology=_FakeOntology([_Ont(slug="clinical")]),
        repo=repo,
        prov=prov,
    )
    term = await svc.set_status(
        term_iri="ex:Patient",
        status=GlossaryStatus.APPROVED,
        actor="steward-42",
        role="steward",
    )
    assert term is not None
    assert term.status == GlossaryStatus.APPROVED
    assert prov.calls and prov.calls[0]["type"] == "glossary.status"
    assert prov.calls[0]["target_iri"] == "ex:Patient"


@pytest.mark.asyncio
async def test_export_csv_has_header_and_rows(tmp_path: Path) -> None:
    repo = GlossaryRepo(tmp_path / "gloss.db")
    await repo.init_schema()
    falkor = _FakeFalkor(
        {
            "onto:clinical": [
                {
                    "iri": "ex:Patient",
                    "label": "Patient",
                    "definition": "A person under care.",
                    "labels": ["Class"],
                }
            ]
        }
    )
    svc = GlossaryService(
        falkor=falkor,
        ontology=_FakeOntology([_Ont(slug="clinical")]),
        repo=repo,
    )
    csv_text = await svc.export_csv()
    lines = csv_text.strip().splitlines()
    assert lines[0].startswith("iri,kind,ontology,label,definition")
    assert any("ex:Patient" in line for line in lines[1:])
