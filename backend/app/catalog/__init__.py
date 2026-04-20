"""Data Products catalog.

A Data Product bundles ontology classes + SHACL shapes + saved NL
queries + a datasource binding under an owner, SLA, and description.
Shoppable at `/catalog`. This is the surface a business user browses
when they ask "what data can I ask questions against?"
"""

from app.catalog.models import (
    CatalogProduct,
    CatalogProductStatus,
    CatalogProposal,
    CatalogProposalStatus,
)
from app.catalog.repo import CatalogRepo
from app.catalog.service import CatalogService

__all__ = [
    "CatalogProduct",
    "CatalogProductStatus",
    "CatalogProposal",
    "CatalogProposalStatus",
    "CatalogRepo",
    "CatalogService",
]
