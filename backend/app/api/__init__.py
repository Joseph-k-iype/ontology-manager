"""FastAPI routers. Routers are thin — business logic lives in services."""

from fastapi import APIRouter

from app.api.activities import router as activities_router
from app.api.alignments import router as alignments_router
from app.api.authoring import router as authoring_router
from app.api.bindings import router as bindings_router
from app.api.catalog import router as catalog_router
from app.api.core import router as core_router
from app.api.dashboard import router as dashboard_router
from app.api.glossary import router as glossary_router
from app.api.health import router as health_router
from app.api.impact import router as impact_router
from app.api.ingest import router as ingest_router
from app.api.lineage import router as lineage_router
from app.api.ontologies import router as ontologies_router
from app.api.projects import router as projects_router
from app.api.query import router as query_router
from app.api.reasoner import router as reasoner_router
from app.api.search import router as search_router
from app.api.shapes import router as shapes_router
from app.api.versions import router as versions_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(ontologies_router)
api_router.include_router(shapes_router)
api_router.include_router(reasoner_router)
api_router.include_router(versions_router)
api_router.include_router(query_router)
api_router.include_router(alignments_router)
api_router.include_router(activities_router)
api_router.include_router(projects_router)
api_router.include_router(core_router)
api_router.include_router(bindings_router)
api_router.include_router(search_router)
api_router.include_router(ingest_router)
api_router.include_router(glossary_router)
api_router.include_router(impact_router)
api_router.include_router(dashboard_router)
api_router.include_router(catalog_router)
api_router.include_router(lineage_router)
api_router.include_router(authoring_router)

__all__ = ["api_router"]
