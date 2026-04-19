"""Unit tests for the project scoping layer (Phase 9).

No FalkorDB required — ProjectService only touches SQLite. PROV-O
emission is exercised via a fake recorder that captures calls.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.auth.rbac import Role
from app.core.exceptions import ConflictError, NotFoundError, ValidationFailed
from app.projects.models import ProjectRole
from app.projects.service import ProjectService


class FakeProv:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def record(self, **kwargs) -> None:
        self.calls.append(kwargs)


@pytest.fixture
async def svc(tmp_path: Path) -> ProjectService:
    s = ProjectService(sqlite_path=tmp_path / "test.db")
    s.set_prov(FakeProv())
    await s.init_schema()
    return s


@pytest.mark.asyncio
async def test_default_workspace_auto_created(svc: ProjectService) -> None:
    ws = await svc.get_default_workspace()
    assert ws.slug == "default"
    assert ws.id >= 1


@pytest.mark.asyncio
async def test_create_project_enrolls_owner_as_architect(svc: ProjectService) -> None:
    project = await svc.create_project(
        slug="patient-360", name="Patient 360", owner_actor="alice"
    )
    assert project.owner_actor == "alice"
    members = await svc.list_memberships(project.id)
    assert any(m.actor == "alice" and m.role == ProjectRole.ARCHITECT for m in members)


@pytest.mark.asyncio
async def test_create_project_emits_prov(svc: ProjectService) -> None:
    prov = svc._prov  # type: ignore[attr-defined]
    await svc.create_project(slug="acme", name="Acme", owner_actor="alice")
    types_ = [c["type"] for c in prov.calls]
    assert "project.create" in types_


@pytest.mark.asyncio
async def test_duplicate_project_slug_rejected(svc: ProjectService) -> None:
    await svc.create_project(slug="acme", name="Acme", owner_actor="alice")
    with pytest.raises(ConflictError):
        await svc.create_project(slug="acme", name="Acme 2", owner_actor="bob")


@pytest.mark.asyncio
async def test_slug_validation(svc: ProjectService) -> None:
    with pytest.raises(ValidationFailed):
        await svc.create_project(slug="NotASlug!", name="x", owner_actor="a")


@pytest.mark.asyncio
async def test_project_isolation(svc: ProjectService) -> None:
    """Project A membership does not grant access to project B."""
    a = await svc.create_project(slug="a", name="A", owner_actor="alice")
    b = await svc.create_project(slug="b", name="B", owner_actor="bob")
    # Alice owns A, Bob owns B.
    alice_can_a = await svc.actor_has_project_role(
        actor="alice", global_role=Role.BROWSER, project_id=a.id, required=ProjectRole.ARCHITECT
    )
    alice_can_b = await svc.actor_has_project_role(
        actor="alice", global_role=Role.BROWSER, project_id=b.id, required=ProjectRole.ARCHITECT
    )
    assert alice_can_a is True
    assert alice_can_b is False


@pytest.mark.asyncio
async def test_global_architect_has_project_viewer_fallback(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    # Carol has no membership on project p, but has global architect.
    assert await svc.actor_has_project_role(
        actor="carol",
        global_role=Role.ARCHITECT,
        project_id=project.id,
        required=ProjectRole.VIEWER,
    ) is True


@pytest.mark.asyncio
async def test_browser_global_role_cannot_do_architect_on_project(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    assert await svc.actor_has_project_role(
        actor="carol",
        global_role=Role.BROWSER,
        project_id=project.id,
        required=ProjectRole.ARCHITECT,
    ) is False


@pytest.mark.asyncio
async def test_membership_role_ranking(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    # Bob is a project steward.
    await svc.upsert_membership(
        project_id=project.id, actor="bob", role=ProjectRole.STEWARD
    )
    # Steward >= viewer
    assert await svc.actor_has_project_role(
        actor="bob",
        global_role=Role.BROWSER,
        project_id=project.id,
        required=ProjectRole.VIEWER,
    ) is True
    # Steward < architect
    assert await svc.actor_has_project_role(
        actor="bob",
        global_role=Role.BROWSER,
        project_id=project.id,
        required=ProjectRole.ARCHITECT,
    ) is False


@pytest.mark.asyncio
async def test_attach_ontology(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    po = await svc.attach_ontology(
        project_id=project.id, ontology_slug="clinical-care", role="spoke"
    )
    assert po.ontology_slug == "clinical-care"
    assert po.role == "spoke"
    all_ = await svc.list_project_ontologies(project.id)
    assert len(all_) == 1


@pytest.mark.asyncio
async def test_attach_ontology_invalid_role(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    with pytest.raises(ValidationFailed):
        await svc.attach_ontology(
            project_id=project.id, ontology_slug="x", role="not-a-role"
        )


@pytest.mark.asyncio
async def test_system_database_datasource_chain(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    system = await svc.create_system(
        project_id=project.id, slug="salesforce", name="Salesforce", kind="app"
    )
    database = await svc.create_database(
        system_id=system.id, slug="prod", name="Prod Schema", engine="postgres"
    )
    ds = await svc.create_datasource(
        database_id=database.id, slug="read-replica", secret_env_var="PG_URL"
    )
    assert ds.read_only is True
    assert await svc.project_id_for_datasource(ds.id) == project.id


@pytest.mark.asyncio
async def test_invalid_system_kind_rejected(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    with pytest.raises(ValidationFailed):
        await svc.create_system(
            project_id=project.id, slug="s", name="s", kind="not-a-kind"
        )


@pytest.mark.asyncio
async def test_invalid_engine_rejected(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    system = await svc.create_system(
        project_id=project.id, slug="s", name="s", kind="app"
    )
    with pytest.raises(ValidationFailed):
        await svc.create_database(
            system_id=system.id, slug="d", name="d", engine="mongo-or-something"
        )


@pytest.mark.asyncio
async def test_delete_project_cascades(svc: ProjectService) -> None:
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    system = await svc.create_system(
        project_id=project.id, slug="s", name="s", kind="app"
    )
    await svc.delete_project(project.id)
    with pytest.raises(NotFoundError):
        await svc.get_project(project.id)
    # Cascading delete: system gone too.
    systems = await svc.list_systems(project.id)
    assert systems == []


@pytest.mark.asyncio
async def test_datasource_prov_carries_datasource_id(svc: ProjectService) -> None:
    prov = svc._prov  # type: ignore[attr-defined]
    project = await svc.create_project(slug="p", name="P", owner_actor="alice")
    system = await svc.create_system(
        project_id=project.id, slug="s", name="s", kind="app"
    )
    database = await svc.create_database(
        system_id=system.id, slug="d", name="d", engine="postgres"
    )
    ds = await svc.create_datasource(database_id=database.id, slug="ds")
    ds_create = next(c for c in prov.calls if c["type"] == "project.datasource.create")
    assert ds_create["project_id"] == project.id
    assert ds_create["datasource_id"] == ds.id
