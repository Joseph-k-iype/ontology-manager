"""Dataclasses + enums for the catalog + proposal workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class CatalogProductStatus(str, Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    RETIRED = "retired"


@dataclass
class CatalogProduct:
    id: int
    project_id: int
    slug: str
    name: str
    description: str | None
    owner_actor: str
    sla: str | None
    status: CatalogProductStatus
    classes: list[str] = field(default_factory=list)
    shapes: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    datasource_ids: list[int] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "projectId": self.project_id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "ownerActor": self.owner_actor,
            "sla": self.sla,
            "status": self.status.value,
            "classes": list(self.classes),
            "shapes": list(self.shapes),
            "queries": list(self.queries),
            "datasourceIds": list(self.datasource_ids),
            "tags": list(self.tags),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


class CatalogProposalStatus(str, Enum):
    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"
    MERGED = "merged"


@dataclass
class CatalogProposal:
    id: int
    project_id: int | None
    target_ontology: str
    title: str
    summary: str
    diff_json: dict[str, Any]
    author: str
    status: CatalogProposalStatus
    reviewer: str | None
    review_note: str | None
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "projectId": self.project_id,
            "targetOntology": self.target_ontology,
            "title": self.title,
            "summary": self.summary,
            "diff": self.diff_json,
            "author": self.author,
            "status": self.status.value,
            "reviewer": self.reviewer,
            "reviewNote": self.review_note,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }
