"""Unit tests for `LineageService`.

Exercises the full stitching pass: looks up an individual's class in
the ontology graph, walks to bindings via `BindingRepo`, and reaches
for PROV-O activities. Falkor is stubbed with a fragment-matching
fake so we pin the expected query shapes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.bindings.models import BindingMode, IngestStatus
from app.bindings.repo import BindingRepo
from app.lineage.service import LineageService


class _FakeFalkor:
    def __init__(self, canned: dict[str, list[dict]]) -> None:
        self._canned = canned

    async def query(self, graph: str, cypher: str, params: dict) -> list[dict]:
        for key, rows in self._canned.items():
            g, frag = key.split("|", 1)
            if g == graph and frag in cypher:
                return rows
        return []


@pytest.mark.asyncio
async def test_lineage_stitches_class_binding_run_activity(tmp_path: Path) -> None:
    br = BindingRepo(tmp_path / "lineage.db")
    await br.init_schema()
    binding = await br.create_binding(
        project_id=1,
        ontology_slug="clinical",
        class_iri="ex:Patient",
        datasource_id=99,
        mode=BindingMode.HYBRID,
        table="public.patients",
        pk_column="id",
        label_column="full_name",
        iri_template="ds:p/{id}",
        predicates=[],
        refresh_cron=None,
    )
    run = await br.start_run(binding.id)
    await br.finish_run(
        run.id, rows_seen=100, rows_upserted=100, status=IngestStatus.SUCCESS
    )

    falkor = _FakeFalkor(
        {
            "onto:clinical|MATCH (i:Individual {iri: $iri})-[:INSTANCE_OF]->(c:Class)":
                [{"iri": "ex:Patient"}],
            "prov|MATCH (a:Activity)":
                [
                    {
                        "iri": "urn:prov:activity:1",
                        "type": "bindings.ingest",
                        "targetSlug": "clinical",
                        "targetIri": "ex:Patient",
                        "projectId": 1,
                        "datasourceId": 99,
                        "actor": "system",
                        "role": "steward",
                        "startedAt": "2026-04-20T00:00:00Z",
                        "endedAt": "2026-04-20T00:00:01Z",
                        "payloadJson": "{}",
                    }
                ],
        }
    )

    class _StubProv:
        async def record(self, **_: object) -> None:  # pragma: no cover
            pass

    svc = LineageService(falkor=falkor, binding_repo=br, prov=_StubProv())  # type: ignore[arg-type]
    report = await svc.for_individual(
        ontology_slug="clinical", individual_iri="ds:p/1"
    )

    kinds = {n.kind for n in report.nodes}
    assert {"individual", "class", "binding", "datasource", "ingest_run", "activity"}.issubset(
        kinds
    )
    assert report.class_iri == "ex:Patient"
    assert any(e.label == "instanceOf" for e in report.edges)
    assert any(e.label == "ingested by" for e in report.edges)
    assert any(e.label == "activity" for e in report.edges)


@pytest.mark.asyncio
async def test_lineage_warns_when_no_bindings(tmp_path: Path) -> None:
    br = BindingRepo(tmp_path / "lineage2.db")
    await br.init_schema()

    falkor = _FakeFalkor(
        {
            "onto:x|MATCH (i:Individual {iri: $iri})":
                [{"iri": "ex:Manual"}],
        }
    )
    svc = LineageService(falkor=falkor, binding_repo=br, prov=None)
    report = await svc.for_individual(ontology_slug="x", individual_iri="ex:m-1")
    assert report.class_iri == "ex:Manual"
    assert any("no bindings" in w for w in report.warnings)
    # Still produces individual + class nodes.
    kinds = {n.kind for n in report.nodes}
    assert {"individual", "class"}.issubset(kinds)


@pytest.mark.asyncio
async def test_lineage_tolerates_missing_class(tmp_path: Path) -> None:
    br = BindingRepo(tmp_path / "lineage3.db")
    await br.init_schema()

    falkor = _FakeFalkor({})  # no rows for anything
    svc = LineageService(falkor=falkor, binding_repo=br, prov=None)
    report = await svc.for_individual(
        ontology_slug="unknown", individual_iri="ex:nobody"
    )
    assert report.class_iri is None
    kinds = {n.kind for n in report.nodes}
    assert kinds == {"individual"}
