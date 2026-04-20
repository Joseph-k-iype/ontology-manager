"""Unit tests for Phase 12 physical-data bindings.

Exercises BindingRepo (SQLite), the binding materializer (CSV connector
+ fake Falkor), and the BindingService orchestration. No real FalkorDB
or asyncpg required.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.bindings.materializer import BindingMaterializer, render_iri
from app.bindings.models import Binding, BindingMode, IngestStatus, PredicateSpec
from app.bindings.repo import BindingRepo
from app.bindings.service import BindingService
from app.connectors.csv_connector import CSVConnector
from app.projects.service import ProjectService


class FakeFalkor:
    """Captures every Cypher query issued during materialisation."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    async def query(self, graph_key: str, cypher: str, params: dict | None = None):
        self.calls.append((graph_key, cypher, dict(params or {})))
        return []


class FakeProv:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def record(self, **kwargs) -> None:
        self.calls.append(kwargs)


@pytest.fixture
def patients_csv(tmp_path: Path) -> Path:
    p = tmp_path / "patients.csv"
    p.write_text(
        "patient_id,full_name,dob\n"
        "p-001,Alice Akin,1980-01-02\n"
        "p-002,Bob Brown,1975-11-30\n"
        "p-003,Carla Chen,1990-06-15\n",
        encoding="utf-8",
    )
    return p


# ---------- render_iri ----------


def test_render_iri_substitutes_placeholders() -> None:
    iri = render_iri("ds:patients/{patient_id}", {"patient_id": "p-001"})
    assert iri == "ds:patients/p-001"


def test_render_iri_raises_on_missing_column() -> None:
    with pytest.raises(KeyError):
        render_iri("ds:{patient_id}", {"other": "x"})


# ---------- BindingRepo ----------


@pytest.mark.asyncio
async def test_binding_repo_roundtrip(tmp_path: Path) -> None:
    repo = BindingRepo(sqlite_path=tmp_path / "bindings.db")
    await repo.init_schema()

    binding = await repo.create_binding(
        project_id=1,
        ontology_slug="clinical-care",
        class_iri="https://example.com/onto#Patient",
        datasource_id=2,
        mode=BindingMode.MATERIALIZE,
        table="public.patients",
        pk_column="patient_id",
        label_column="full_name",
        iri_template="ds:patients/{patient_id}",
        predicates=[
            PredicateSpec(
                predicate="https://example.com/onto#hasDOB",
                column="dob",
                datatype="http://www.w3.org/2001/XMLSchema#date",
            )
        ],
        refresh_cron=None,
    )
    assert binding.id > 0

    got = await repo.get_binding(binding.id)
    assert got is not None
    assert got.class_iri == binding.class_iri
    assert len(got.predicates) == 1
    assert got.predicates[0].column == "dob"

    listed = await repo.list_bindings(project_id=1)
    assert len(listed) == 1


@pytest.mark.asyncio
async def test_binding_repo_run_lifecycle(tmp_path: Path) -> None:
    repo = BindingRepo(sqlite_path=tmp_path / "bindings.db")
    await repo.init_schema()
    binding = await repo.create_binding(
        project_id=1,
        ontology_slug="c",
        class_iri="c:Patient",
        datasource_id=2,
        mode=BindingMode.HYBRID,
        table="t",
        pk_column="id",
        label_column=None,
        iri_template="ds:{id}",
        predicates=[],
        refresh_cron=None,
    )
    run = await repo.start_run(binding.id)
    assert run.status is IngestStatus.RUNNING
    finished = await repo.finish_run(
        run.id,
        rows_seen=3,
        rows_upserted=3,
        status=IngestStatus.OK,
    )
    assert finished.status is IngestStatus.OK
    assert finished.rows_seen == 3
    runs = await repo.list_runs(binding_id=binding.id)
    assert len(runs) == 1


# ---------- BindingMaterializer ----------


@pytest.mark.asyncio
async def test_materializer_emits_individual_merges(patients_csv: Path) -> None:
    falkor = FakeFalkor()
    materializer = BindingMaterializer(falkor, page_size=2)
    connector = CSVConnector(patients_csv, primary_key="patient_id")
    binding = Binding(
        id=1,
        project_id=1,
        ontology_slug="clinical",
        class_iri="https://example.com/onto#Patient",
        datasource_id=1,
        mode=BindingMode.MATERIALIZE,
        table="patients",
        pk_column="patient_id",
        label_column="full_name",
        iri_template="ds:patients/{patient_id}",
        predicates=[
            PredicateSpec(
                predicate="https://example.com/onto#hasDOB",
                column="dob",
                datatype="http://www.w3.org/2001/XMLSchema#date",
            )
        ],
        refresh_cron=None,
    )
    result = await materializer.run(binding, connector, graph_key="onto:clinical")
    assert result.status is IngestStatus.OK
    assert result.rows_seen == 3
    assert result.rows_upserted == 3

    class_merges = [c for c in falkor.calls if "MERGE (c:Class" in c[1]]
    individual_merges = [c for c in falkor.calls if "MERGE (i:Individual" in c[1]]
    dob_sets = [c for c in falkor.calls if "hasDOB" in c[1]]
    assert len(class_merges) == 3  # per-row shell merge
    assert len(individual_merges) == 3
    assert len(dob_sets) == 3
    iris = {call[2]["iri"] for call in individual_merges}
    assert iris == {
        "ds:patients/p-001",
        "ds:patients/p-002",
        "ds:patients/p-003",
    }


@pytest.mark.asyncio
async def test_materializer_hybrid_skips_predicates(patients_csv: Path) -> None:
    falkor = FakeFalkor()
    materializer = BindingMaterializer(falkor)
    connector = CSVConnector(patients_csv, primary_key="patient_id")
    binding = Binding(
        id=1,
        project_id=1,
        ontology_slug="clinical",
        class_iri="https://example.com/onto#Patient",
        datasource_id=1,
        mode=BindingMode.HYBRID,
        table="patients",
        pk_column="patient_id",
        label_column="full_name",
        iri_template="ds:patients/{patient_id}",
        predicates=[
            PredicateSpec(
                predicate="https://example.com/onto#hasDOB", column="dob"
            )
        ],
        refresh_cron=None,
    )
    result = await materializer.run(binding, connector, graph_key="onto:clinical")
    assert result.status is IngestStatus.OK
    # no per-predicate SET in hybrid
    assert not any("hasDOB" in c[1] for c in falkor.calls)


@pytest.mark.asyncio
async def test_materializer_virtual_is_noop() -> None:
    falkor = FakeFalkor()
    materializer = BindingMaterializer(falkor)
    binding = Binding(
        id=1,
        project_id=1,
        ontology_slug="x",
        class_iri="x:Y",
        datasource_id=1,
        mode=BindingMode.VIRTUAL,
        table="t",
        pk_column="id",
        label_column=None,
        iri_template="x:{id}",
        predicates=[],
        refresh_cron=None,
    )
    # any connector is fine — virtual must not touch it
    result = await materializer.run(binding, connector=object(), graph_key="g")  # type: ignore[arg-type]
    assert result.status is IngestStatus.OK
    assert result.rows_seen == 0
    assert falkor.calls == []


@pytest.mark.asyncio
async def test_materializer_fails_on_missing_template_column(tmp_path: Path) -> None:
    csv = tmp_path / "rows.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    materializer = BindingMaterializer(FakeFalkor())
    connector = CSVConnector(csv)
    binding = Binding(
        id=1,
        project_id=1,
        ontology_slug="x",
        class_iri="x:C",
        datasource_id=1,
        mode=BindingMode.MATERIALIZE,
        table="rows",
        pk_column="a",
        label_column=None,
        iri_template="ds:{missing}",
        predicates=[],
        refresh_cron=None,
    )
    result = await materializer.run(binding, connector, graph_key="g")
    assert result.status is IngestStatus.FAILED
    assert "missing" in (result.error or "")


# ---------- BindingService (end-to-end with project metadata) ----------


@pytest.fixture
async def project_stack(tmp_path: Path) -> tuple[ProjectService, int, int]:
    ps = ProjectService(sqlite_path=tmp_path / "semantic.db")
    ps.set_prov(FakeProv())
    await ps.init_schema()
    project = await ps.create_project(slug="p1", name="P1", owner_actor="alice")
    system = await ps.create_system(
        project_id=project.id, slug="sys", name="Sys", kind="app", actor="alice"
    )
    db = await ps.create_database(
        system_id=system.id, slug="db", name="DB", engine="csv", actor="alice"
    )
    ds = await ps.create_datasource(
        database_id=db.id, slug="src", actor="alice"
    )
    return ps, project.id, ds.id


@pytest.mark.asyncio
async def test_binding_service_create_emits_prov(
    tmp_path: Path, project_stack: tuple[ProjectService, int, int]
) -> None:
    ps, project_id, ds_id = project_stack
    repo = BindingRepo(sqlite_path=tmp_path / "bindings.db")
    await repo.init_schema()
    svc = BindingService(repo=repo, falkor=FakeFalkor(), project_service=ps)

    binding = await svc.create_binding(
        project_id=project_id,
        ontology_slug="clinical",
        class_iri="c:Patient",
        datasource_id=ds_id,
        mode=BindingMode.MATERIALIZE,
        table="patients",
        pk_column="id",
        label_column="name",
        iri_template="ds:{id}",
        predicates=[],
        actor="alice",
    )
    assert binding.id > 0
    prov: FakeProv = ps._prov  # type: ignore[attr-defined]
    assert any(c["type"] == "binding.create" for c in prov.calls)


@pytest.mark.asyncio
async def test_binding_service_rejects_template_without_placeholder(
    tmp_path: Path, project_stack: tuple[ProjectService, int, int]
) -> None:
    ps, project_id, ds_id = project_stack
    repo = BindingRepo(sqlite_path=tmp_path / "bindings.db")
    await repo.init_schema()
    svc = BindingService(repo=repo, falkor=FakeFalkor(), project_service=ps)
    with pytest.raises(ValueError):
        await svc.create_binding(
            project_id=project_id,
            ontology_slug="x",
            class_iri="x:C",
            datasource_id=ds_id,
            mode=BindingMode.MATERIALIZE,
            table="t",
            pk_column="id",
            label_column=None,
            iri_template="ds:no-placeholder",
            predicates=[],
        )


@pytest.mark.asyncio
async def test_binding_service_run_ingest_with_injected_connector(
    tmp_path: Path,
    patients_csv: Path,
    project_stack: tuple[ProjectService, int, int],
) -> None:
    ps, project_id, ds_id = project_stack
    repo = BindingRepo(sqlite_path=tmp_path / "bindings.db")
    await repo.init_schema()
    falkor = FakeFalkor()
    svc = BindingService(repo=repo, falkor=falkor, project_service=ps)

    binding = await svc.create_binding(
        project_id=project_id,
        ontology_slug="clinical",
        class_iri="c:Patient",
        datasource_id=ds_id,
        mode=BindingMode.MATERIALIZE,
        table="patients",
        pk_column="patient_id",
        label_column="full_name",
        iri_template="ds:patients/{patient_id}",
        predicates=[],
        actor="alice",
    )
    run = await svc.run_ingest(
        binding.id,
        graph_key="onto:clinical",
        actor="alice",
        connector=CSVConnector(patients_csv, primary_key="patient_id"),
    )
    assert run.status is IngestStatus.OK
    assert run.rows_seen == 3
    assert run.rows_upserted == 3

    prov: FakeProv = ps._prov  # type: ignore[attr-defined]
    types_ = [c["type"] for c in prov.calls]
    assert "binding.ingest" in types_
