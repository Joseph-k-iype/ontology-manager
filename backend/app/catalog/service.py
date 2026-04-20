"""Business rules for the catalog + proposal workflow.

The catalog module never mutates ontology state directly — it stores
proposals, lets reviewers approve them, and then exposes the accepted
diff to the caller who is authorised to apply it. This keeps the
module safely decoupled from the ontology service: the same proposal
store feeds the authoring assistant, the change-impact modal, and the
/proposals review surface.
"""

from __future__ import annotations

from typing import Any

from app.catalog.models import (
    CatalogProduct,
    CatalogProductStatus,
    CatalogProposal,
    CatalogProposalStatus,
)
from app.catalog.repo import CatalogRepo
from app.governance.prov import ProvService


class CatalogService:
    def __init__(
        self,
        repo: CatalogRepo,
        *,
        prov: ProvService | None = None,
    ) -> None:
        self._repo = repo
        self._prov = prov

    # ---------- products ----------

    async def create_product(
        self,
        *,
        project_id: int,
        slug: str,
        name: str,
        description: str | None,
        owner_actor: str,
        sla: str | None = None,
        classes: list[str] | None = None,
        shapes: list[str] | None = None,
        queries: list[str] | None = None,
        datasource_ids: list[int] | None = None,
        tags: list[str] | None = None,
        actor: str = "system",
        role: str | None = None,
    ) -> CatalogProduct:
        product = await self._repo.create_product(
            project_id=project_id,
            slug=slug,
            name=name,
            description=description,
            owner_actor=owner_actor,
            sla=sla,
            classes=classes,
            shapes=shapes,
            queries=queries,
            datasource_ids=datasource_ids,
            tags=tags,
        )
        await self._record(
            type="catalog.createProduct",
            project_id=project_id,
            actor=actor,
            role=role,
            payload={"slug": slug, "name": name},
        )
        return product

    async def update_product(
        self,
        product_id: int,
        *,
        actor: str = "system",
        role: str | None = None,
        **changes: Any,
    ) -> CatalogProduct | None:
        product = await self._repo.update_product(product_id, **changes)
        if product is not None:
            await self._record(
                type="catalog.updateProduct",
                project_id=product.project_id,
                actor=actor,
                role=role,
                payload={
                    "slug": product.slug,
                    "changes": [k for k, v in changes.items() if v is not None],
                },
            )
        return product

    async def publish_product(
        self,
        product_id: int,
        *,
        actor: str = "system",
        role: str | None = None,
    ) -> CatalogProduct | None:
        product = await self._repo.update_product(
            product_id, status=CatalogProductStatus.PUBLISHED
        )
        if product is not None:
            await self._record(
                type="catalog.publishProduct",
                project_id=product.project_id,
                actor=actor,
                role=role,
                payload={"slug": product.slug},
            )
        return product

    async def retire_product(
        self,
        product_id: int,
        *,
        actor: str = "system",
        role: str | None = None,
    ) -> CatalogProduct | None:
        product = await self._repo.update_product(
            product_id, status=CatalogProductStatus.RETIRED
        )
        if product is not None:
            await self._record(
                type="catalog.retireProduct",
                project_id=product.project_id,
                actor=actor,
                role=role,
                payload={"slug": product.slug},
            )
        return product

    async def list_products(
        self,
        *,
        project_id: int | None = None,
        status: CatalogProductStatus | None = None,
    ) -> list[CatalogProduct]:
        return await self._repo.list_products(project_id=project_id, status=status)

    async def get_product(self, product_id: int) -> CatalogProduct | None:
        return await self._repo.get_product(product_id)

    async def delete_product(
        self,
        product_id: int,
        *,
        actor: str = "system",
        role: str | None = None,
    ) -> None:
        product = await self._repo.get_product(product_id)
        await self._repo.delete_product(product_id)
        if product is not None:
            await self._record(
                type="catalog.deleteProduct",
                project_id=product.project_id,
                actor=actor,
                role=role,
                payload={"slug": product.slug},
            )

    # ---------- proposals ----------

    async def create_proposal(
        self,
        *,
        project_id: int | None,
        target_ontology: str,
        title: str,
        summary: str,
        diff: dict[str, Any],
        author: str,
        role: str | None = None,
    ) -> CatalogProposal:
        proposal = await self._repo.create_proposal(
            project_id=project_id,
            target_ontology=target_ontology,
            title=title,
            summary=summary,
            diff=diff,
            author=author,
        )
        await self._record(
            type="proposal.open",
            target_slug=target_ontology,
            project_id=project_id,
            actor=author,
            role=role,
            payload={"id": proposal.id, "title": title},
        )
        return proposal

    async def approve_proposal(
        self,
        proposal_id: int,
        *,
        reviewer: str,
        role: str | None = None,
        note: str | None = None,
    ) -> CatalogProposal | None:
        proposal = await self._repo.update_proposal_status(
            proposal_id,
            status=CatalogProposalStatus.APPROVED,
            reviewer=reviewer,
            review_note=note,
        )
        if proposal is not None:
            await self._record(
                type="proposal.approve",
                target_slug=proposal.target_ontology,
                project_id=proposal.project_id,
                actor=reviewer,
                role=role,
                payload={"id": proposal.id},
            )
        return proposal

    async def reject_proposal(
        self,
        proposal_id: int,
        *,
        reviewer: str,
        role: str | None = None,
        note: str | None = None,
    ) -> CatalogProposal | None:
        proposal = await self._repo.update_proposal_status(
            proposal_id,
            status=CatalogProposalStatus.REJECTED,
            reviewer=reviewer,
            review_note=note,
        )
        if proposal is not None:
            await self._record(
                type="proposal.reject",
                target_slug=proposal.target_ontology,
                project_id=proposal.project_id,
                actor=reviewer,
                role=role,
                payload={"id": proposal.id},
            )
        return proposal

    async def mark_merged(
        self,
        proposal_id: int,
        *,
        reviewer: str,
        role: str | None = None,
        note: str | None = None,
    ) -> CatalogProposal | None:
        proposal = await self._repo.update_proposal_status(
            proposal_id,
            status=CatalogProposalStatus.MERGED,
            reviewer=reviewer,
            review_note=note,
        )
        if proposal is not None:
            await self._record(
                type="proposal.merge",
                target_slug=proposal.target_ontology,
                project_id=proposal.project_id,
                actor=reviewer,
                role=role,
                payload={"id": proposal.id},
            )
        return proposal

    async def list_proposals(
        self,
        *,
        target_ontology: str | None = None,
        status: CatalogProposalStatus | None = None,
        project_id: int | None = None,
    ) -> list[CatalogProposal]:
        return await self._repo.list_proposals(
            target_ontology=target_ontology,
            status=status,
            project_id=project_id,
        )

    async def get_proposal(self, proposal_id: int) -> CatalogProposal | None:
        return await self._repo.get_proposal(proposal_id)

    # ---------- prov helper ----------

    async def _record(self, **kwargs: Any) -> None:
        if self._prov is None:
            return
        try:
            await self._prov.record(**kwargs)
        except Exception:  # pragma: no cover - PROV must never block a write
            pass
