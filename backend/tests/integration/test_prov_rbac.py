"""Phase 7 — PROV-O activity emission + RBAC.

Covers:
- ProvService writes + lists activities in the `prov` FalkorDB graph.
- OntologyService, Materializer, and AlignmentRepo emit activities on
  mutations when prov is attached (and remain silent when it isn't).
- RBAC `require_role` dependency enforces role checks using X-Role / X-Actor
  headers.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.alignment.repo import ALIGNMENT_GRAPH, AlignmentRepo
from app.auth.rbac import Identity, Role, current_identity, require_role
from app.falkor.client import FalkorClient
from app.governance.prov import PROV_GRAPH, ProvService
from app.ontology.service import OntologyService
from app.reasoner import Materializer


@pytest_asyncio.fixture
async def ctx(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.sqlite"
        onto = OntologyService(falkor_client, db)
        await onto.init_db()
        prov = ProvService(falkor=falkor_client)

        await falkor_client.drop_graph(PROV_GRAPH)
        await falkor_client.drop_graph(ALIGNMENT_GRAPH)
        await falkor_client.drop_graph("onto:prov-test")
        await falkor_client.drop_graph("onto:prov-hub")

        onto.set_prov(prov)
        materializer = Materializer(falkor=falkor_client, ontology=onto)
        materializer.set_prov(prov)
        alignment_repo = AlignmentRepo(falkor=falkor_client)
        alignment_repo.set_prov(prov)

        yield onto, prov, materializer, alignment_repo


@pytest.mark.asyncio
async def test_ontology_create_upsert_delete_emits_prov(ctx) -> None:
    onto, prov, _, _ = ctx
    await onto.create(slug="prov-test", role="spoke")
    await onto.upsert_class(
        "prov-test",
        iri="https://ex/Foo",
        labels=[{"value": "Foo", "lang": "en"}],
    )
    await onto.delete_class("prov-test", "https://ex/Foo")

    rows = await prov.list_for_slug("prov-test", limit=10)
    types = [r.type for r in rows]
    assert "ontology.create" in types
    assert "ontology.upsertClass" in types
    assert "ontology.deleteClass" in types


@pytest.mark.asyncio
async def test_materialize_emits_prov(ctx) -> None:
    onto, prov, materializer, _ = ctx
    await onto.create(slug="prov-test", role="spoke")
    for iri in ("https://ex/A", "https://ex/B"):
        await onto.upsert_class(
            "prov-test",
            iri=iri,
            labels=[{"value": iri.rsplit("/", 1)[-1], "lang": "en"}],
        )
    await onto.upsert_class(
        "prov-test",
        iri="https://ex/B",
        parents=["https://ex/A"],
    )
    await materializer.materialize("prov-test")
    rows = await prov.list_for_slug("prov-test", limit=20)
    types = [r.type for r in rows]
    assert "reasoner.materialize" in types


@pytest.mark.asyncio
async def test_alignment_emits_prov(ctx) -> None:
    _, prov, _, repo = ctx
    await repo.upsert(
        source_slug="prov-test",
        source_iri="https://spoke/Dog",
        target_slug="prov-hub",
        target_iri="https://hub/Animal",
        kind="exactMatch",
        status="accepted",
        confidence=0.95,
        asserted_by="alice",
    )
    recent = await prov.list_recent(limit=10)
    types = [r.type for r in recent]
    assert "alignment.accepted" in types
    activity = next(r for r in recent if r.type == "alignment.accepted")
    assert activity.actor == "alice"
    assert activity.payload["kind"] == "exactMatch"


@pytest.mark.asyncio
async def test_prov_is_noop_without_service() -> None:
    """When set_prov isn't called, mutations must still succeed silently."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.sqlite"
        onto = OntologyService(falkor=_DummyFalkor(), sqlite_path=db)
        await onto.init_db()
        # No .set_prov call. This should not raise.
        await onto.create(slug="noprov", role="spoke")


class _DummyFalkor:
    """Minimal FalkorClient stub — OntologyService only writes to SQLite on create."""

    async def query(self, *args, **kwargs):
        return []

    async def ensure_indexes(self, *args, **kwargs):
        return None

    async def drop_graph(self, *args, **kwargs):
        return None


def _build_rbac_app() -> FastAPI:
    app = FastAPI()

    @app.get("/whoami")
    def whoami(identity: Identity = Depends(current_identity)):
        return {"actor": identity.actor, "role": identity.role.value}

    @app.get("/architect-only")
    def architect(identity: Identity = Depends(require_role(Role.ARCHITECT))):
        return {"ok": True, "role": identity.role.value}

    @app.get("/steward-or-sme")
    def steward_or_sme(
        identity: Identity = Depends(require_role(Role.STEWARD, Role.SME)),
    ):
        return {"ok": True, "role": identity.role.value}

    return app


def test_rbac_default_identity_is_architect():
    client = TestClient(_build_rbac_app())
    resp = client.get("/whoami")
    assert resp.status_code == 200
    assert resp.json()["role"] == "architect"
    assert resp.json()["actor"] == "system"


def test_rbac_reads_headers():
    client = TestClient(_build_rbac_app())
    resp = client.get("/whoami", headers={"X-Actor": "alice", "X-Role": "sme"})
    assert resp.status_code == 200
    assert resp.json() == {"actor": "alice", "role": "sme"}


def test_rbac_require_role_blocks_wrong_role():
    client = TestClient(_build_rbac_app())
    resp = client.get("/architect-only", headers={"X-Role": "browser"})
    assert resp.status_code == 403
    assert "browser" in resp.json()["detail"]["message"]


def test_rbac_require_role_allows_multiple():
    client = TestClient(_build_rbac_app())
    for role in ("steward", "sme"):
        resp = client.get("/steward-or-sme", headers={"X-Role": role})
        assert resp.status_code == 200, role
    resp = client.get("/steward-or-sme", headers={"X-Role": "developer"})
    assert resp.status_code == 403


def test_rbac_rejects_unknown_role():
    client = TestClient(_build_rbac_app())
    resp = client.get("/whoami", headers={"X-Role": "wizard"})
    assert resp.status_code == 400
    assert "wizard" in resp.json()["detail"]["message"]
