"""Unit tests for `CatalogRepo` + `CatalogService`.

These exercise the catalog product lifecycle (draft → publish → retire)
and the proposal workflow (open → approve/reject/merge), with PROV-O
emission stubbed out to a recorder.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.catalog import (
    CatalogProductStatus,
    CatalogProposalStatus,
    CatalogRepo,
    CatalogService,
)


class _FakeProv:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def record(self, **kwargs: object) -> None:
        self.calls.append(dict(kwargs))


# ---------- repo ----------


@pytest.mark.asyncio
async def test_repo_create_and_list_product(tmp_path: Path) -> None:
    repo = CatalogRepo(tmp_path / "cat.db")
    await repo.init_schema()

    p = await repo.create_product(
        project_id=1,
        slug="patient-360",
        name="Patient 360",
        description="Single view of the patient",
        owner_actor="alice",
        sla="99.5%",
        classes=["ex:Patient", "ex:Encounter"],
        tags=["clinical", "gold"],
    )
    assert p.id > 0
    assert p.status == CatalogProductStatus.DRAFT
    assert p.classes == ["ex:Patient", "ex:Encounter"]

    everything = await repo.list_products()
    assert [x.slug for x in everything] == ["patient-360"]

    scoped = await repo.list_products(project_id=1)
    assert len(scoped) == 1

    drafts = await repo.list_products(status=CatalogProductStatus.DRAFT)
    assert len(drafts) == 1
    published = await repo.list_products(status=CatalogProductStatus.PUBLISHED)
    assert published == []


@pytest.mark.asyncio
async def test_repo_update_product(tmp_path: Path) -> None:
    repo = CatalogRepo(tmp_path / "cat.db")
    await repo.init_schema()
    p = await repo.create_product(
        project_id=2,
        slug="p",
        name="P",
        description=None,
        owner_actor="a",
        sla=None,
    )

    updated = await repo.update_product(
        p.id,
        name="P v2",
        status=CatalogProductStatus.PUBLISHED,
        classes=["ex:Foo"],
    )
    assert updated is not None
    assert updated.name == "P v2"
    assert updated.status == CatalogProductStatus.PUBLISHED
    assert updated.classes == ["ex:Foo"]


@pytest.mark.asyncio
async def test_repo_proposal_roundtrip(tmp_path: Path) -> None:
    repo = CatalogRepo(tmp_path / "cat.db")
    await repo.init_schema()

    pr = await repo.create_proposal(
        project_id=1,
        target_ontology="clinical",
        title="Add :HighRiskPatient",
        summary="Subclass of Patient…",
        diff={"addClass": {"newIri": "ex:HighRiskPatient"}},
        author="alice",
    )
    assert pr.status == CatalogProposalStatus.OPEN
    assert pr.diff_json["addClass"]["newIri"] == "ex:HighRiskPatient"

    approved = await repo.update_proposal_status(
        pr.id,
        status=CatalogProposalStatus.APPROVED,
        reviewer="bob",
        review_note="looks good",
    )
    assert approved is not None
    assert approved.status == CatalogProposalStatus.APPROVED
    assert approved.reviewer == "bob"

    open_list = await repo.list_proposals(status=CatalogProposalStatus.OPEN)
    assert open_list == []
    approved_list = await repo.list_proposals(status=CatalogProposalStatus.APPROVED)
    assert len(approved_list) == 1


# ---------- service ----------


@pytest.mark.asyncio
async def test_service_product_lifecycle_records_prov(tmp_path: Path) -> None:
    repo = CatalogRepo(tmp_path / "cat.db")
    await repo.init_schema()
    prov = _FakeProv()
    svc = CatalogService(repo=repo, prov=prov)

    product = await svc.create_product(
        project_id=1,
        slug="p",
        name="P",
        description=None,
        owner_actor="alice",
        actor="alice",
        role="architect",
    )
    assert product.id > 0

    published = await svc.publish_product(product.id, actor="steward", role="steward")
    assert published is not None
    assert published.status == CatalogProductStatus.PUBLISHED

    retired = await svc.retire_product(product.id, actor="steward", role="steward")
    assert retired is not None
    assert retired.status == CatalogProductStatus.RETIRED

    types = [c["type"] for c in prov.calls]
    assert types == [
        "catalog.createProduct",
        "catalog.publishProduct",
        "catalog.retireProduct",
    ]


@pytest.mark.asyncio
async def test_service_proposal_approval(tmp_path: Path) -> None:
    repo = CatalogRepo(tmp_path / "cat.db")
    await repo.init_schema()
    prov = _FakeProv()
    svc = CatalogService(repo=repo, prov=prov)

    proposal = await svc.create_proposal(
        project_id=1,
        target_ontology="clinical",
        title="Add :HighRiskPatient",
        summary="Subclass…",
        diff={"addClass": {"newIri": "ex:HighRiskPatient"}},
        author="alice",
    )
    approved = await svc.approve_proposal(
        proposal.id, reviewer="bob", role="steward", note="ship it"
    )
    assert approved is not None
    assert approved.status == CatalogProposalStatus.APPROVED
    assert approved.reviewer == "bob"

    merged = await svc.mark_merged(proposal.id, reviewer="alice", role="architect")
    assert merged is not None
    assert merged.status == CatalogProposalStatus.MERGED

    types = [c["type"] for c in prov.calls]
    assert types == ["proposal.open", "proposal.approve", "proposal.merge"]


@pytest.mark.asyncio
async def test_service_handles_missing_prov(tmp_path: Path) -> None:
    repo = CatalogRepo(tmp_path / "cat.db")
    await repo.init_schema()
    svc = CatalogService(repo=repo, prov=None)

    p = await svc.create_product(
        project_id=1,
        slug="np",
        name="No Prov",
        description=None,
        owner_actor="a",
    )
    assert p.id > 0
