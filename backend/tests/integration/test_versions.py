"""Phase 4 — version snapshot + diff integration tests."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

from app.core.exceptions import ConflictError, NotFoundError
from app.falkor.client import FalkorClient
from app.governance.versions import VersionService
from app.ontology.service import OntologyService


@pytest_asyncio.fixture
async def services(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.sqlite"
        onto = OntologyService(falkor_client, db)
        await onto.init_db()
        versions = VersionService(db, onto)
        await versions.init_db()
        yield onto, versions


@pytest.mark.asyncio
async def test_snapshot_and_list(services, falkor_client: FalkorClient) -> None:
    onto, versions = services
    slug = "ver-list"
    await falkor_client.drop_graph(f"onto:{slug}")
    await onto.create(slug=slug, role="spoke")
    await onto.upsert_class(slug, iri="https://ex/A")

    rec = await versions.snapshot(slug, "initial")
    assert rec.triples >= 1
    assert rec.label == "initial"

    listed = await versions.list_versions(slug)
    assert len(listed) == 1 and listed[0].id == rec.id

    # Duplicate label → ConflictError.
    with pytest.raises(ConflictError):
        await versions.snapshot(slug, "initial")


@pytest.mark.asyncio
async def test_diff_between_versions(services, falkor_client: FalkorClient) -> None:
    onto, versions = services
    slug = "ver-diff"
    await falkor_client.drop_graph(f"onto:{slug}")
    await onto.create(slug=slug, role="spoke")
    await onto.upsert_class(
        slug, iri="https://ex/A", labels=[{"value": "A", "lang": "en"}]
    )
    v1 = await versions.snapshot(slug, "v1")

    await onto.upsert_class(
        slug, iri="https://ex/B", labels=[{"value": "B", "lang": "en"}]
    )
    await onto.upsert_class(slug, iri="https://ex/A", deprecated=True)
    v2 = await versions.snapshot(slug, "v2")

    diff = await versions.diff(slug, v1.id, v2.id)
    # v2 added B and owl:deprecated true on A
    assert any("https://ex/B" in line for line in diff.added), diff.added
    assert any("deprecated" in line for line in diff.added), diff.added
    # The version-1 export of A had no deprecated axiom; nothing must be
    # removed other than (at most) the label shape — A itself is unchanged.
    removed_joined = "\n".join(diff.removed)
    assert "https://ex/B" not in removed_joined


@pytest.mark.asyncio
async def test_diff_against_current(services, falkor_client: FalkorClient) -> None:
    onto, versions = services
    slug = "ver-current"
    await falkor_client.drop_graph(f"onto:{slug}")
    await onto.create(slug=slug, role="spoke")
    await onto.upsert_class(slug, iri="https://ex/A")
    v1 = await versions.snapshot(slug, "v1")

    await onto.upsert_class(slug, iri="https://ex/NewClass")

    diff = await versions.diff_against_current(slug, v1.id)
    assert any("NewClass" in line for line in diff.added)


@pytest.mark.asyncio
async def test_get_and_delete(services, falkor_client: FalkorClient) -> None:
    onto, versions = services
    slug = "ver-crud"
    await falkor_client.drop_graph(f"onto:{slug}")
    await onto.create(slug=slug, role="spoke")
    await onto.upsert_class(slug, iri="https://ex/A")
    rec = await versions.snapshot(slug, "only")

    ttl = await versions.get_version_ttl(slug, rec.id)
    assert "https://ex/A" in ttl

    await versions.delete_version(slug, rec.id)
    with pytest.raises(NotFoundError):
        await versions.get_version_ttl(slug, rec.id)
