"""FastAPI factory + lifespan.

- Loads config and settings.
- Connects FalkorDB.
- Wires the ontology service.
- Configures CORS.
- Mounts the v1 API router.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents import (
    AlignmentRerankAgent,
    AuthoringAssistantAgent,
    CSVToOntologyAgent,
    NL2CypherAgent,
)
from app.alignment import AlignmentRepo, AlignmentSuggester
from app.api import api_router
from app.bindings import BindingRepo, BindingService
from app.catalog import CatalogRepo, CatalogService
from app.config import get_config, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.security import RateLimitMiddleware, SecurityHeadersMiddleware
from app.core_ontology import AnchorRepo, ThingTreeBuilder, seed_core_workspace
from app.dashboard import DashboardService
from app.embedding import EmbeddingService
from app.falkor.client import FalkorClient
from app.glossary import GlossaryRepo, GlossaryService
from app.governance.prov import ProvService
from app.governance.versions import VersionService
from app.impact import ImpactService
from app.lineage import LineageService
from app.llm import LLMClient
from app.llm.schema_context import SchemaContextBuilder
from app.ontology.service import OntologyService
from app.projects.service import ProjectService
from app.query import CypherExecutor
from app.reasoner import Materializer
from app.search import PaletteService
from app.shacl.service import ShaclService

log = get_logger(__name__)

# Relative default resolves to /app/data inside the container (WORKDIR=/app)
# and to backend/data when running directly from the backend/ directory.
import os as _os
SQLITE_PATH = Path(_os.environ.get("SQLITE_PATH", "data/semantic.db"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    config = get_config()  # validate config early; fail fast on missing keys
    configure_logging(settings.log_level)
    log.info("startup", falkor=f"{settings.falkor_host}:{settings.falkor_port}")

    SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)

    falkor = FalkorClient(
        host=settings.falkor_host,
        port=settings.falkor_port,
        password=settings.falkor_password or None,
    )
    await falkor.connect()

    ontology_service = OntologyService(falkor=falkor, sqlite_path=SQLITE_PATH)
    await ontology_service.init_db()

    shacl_service = ShaclService(sqlite_path=SQLITE_PATH, ontology_service=ontology_service)
    await shacl_service.init_db()

    prov_service = ProvService(falkor=falkor)
    ontology_service.set_prov(prov_service)

    project_service = ProjectService(sqlite_path=SQLITE_PATH)
    project_service.set_prov(prov_service)
    await project_service.init_schema()

    anchor_repo = AnchorRepo(sqlite_path=SQLITE_PATH)
    await anchor_repo.init_schema()
    ontology_service.set_anchor_repo(anchor_repo)
    await seed_core_workspace(falkor)
    thing_tree_builder = ThingTreeBuilder(
        falkor=falkor,
        ontology_service=ontology_service,
        project_service=project_service,
        anchor_repo=anchor_repo,
    )

    materializer = Materializer(falkor=falkor, ontology=ontology_service)
    materializer.set_prov(prov_service)

    version_service = VersionService(
        sqlite_path=SQLITE_PATH, ontology_service=ontology_service
    )
    await version_service.init_db()

    llm = LLMClient(config)
    schema_builder = SchemaContextBuilder(falkor=falkor, ontology=ontology_service)
    cypher_executor = CypherExecutor(falkor=falkor)
    nl2cypher_agent = NL2CypherAgent(
        config=config,
        llm=llm,
        ontology=ontology_service,
        schema_builder=schema_builder,
        executor=cypher_executor,
    )

    embedding_service = EmbeddingService(
        falkor=falkor, ontology=ontology_service, llm=llm
    )
    alignment_repo = AlignmentRepo(falkor=falkor)
    alignment_repo.set_prov(prov_service)
    alignment_rerank_agent = AlignmentRerankAgent(config=config, llm=llm)
    alignment_suggester = AlignmentSuggester(
        ontology=ontology_service,
        embedding=embedding_service,
        rerank=alignment_rerank_agent,
    )

    app.state.falkor = falkor
    app.state.config = config
    app.state.settings = settings
    app.state.ontology_service = ontology_service
    app.state.shacl_service = shacl_service
    app.state.materializer = materializer
    app.state.version_service = version_service
    app.state.llm = llm
    app.state.schema_builder = schema_builder
    app.state.cypher_executor = cypher_executor
    app.state.nl2cypher_agent = nl2cypher_agent
    app.state.embedding_service = embedding_service
    app.state.alignment_repo = alignment_repo
    app.state.alignment_rerank_agent = alignment_rerank_agent
    app.state.alignment_suggester = alignment_suggester
    app.state.prov_service = prov_service
    app.state.project_service = project_service
    app.state.anchor_repo = anchor_repo
    app.state.thing_tree_builder = thing_tree_builder

    binding_repo = BindingRepo(sqlite_path=SQLITE_PATH)
    await binding_repo.init_schema()
    binding_service = BindingService(
        repo=binding_repo,
        falkor=falkor,
        project_service=project_service,
    )
    app.state.binding_repo = binding_repo
    app.state.binding_service = binding_service

    palette_service = PaletteService(falkor=falkor, ontology=ontology_service)
    app.state.palette_service = palette_service

    csv_to_ontology_agent = CSVToOntologyAgent(config=config, llm=llm)
    app.state.csv_to_ontology_agent = csv_to_ontology_agent

    glossary_repo = GlossaryRepo(sqlite_path=SQLITE_PATH)
    await glossary_repo.init_schema()
    glossary_service = GlossaryService(
        falkor=falkor,
        ontology=ontology_service,
        repo=glossary_repo,
        prov=prov_service,
    )
    app.state.glossary_repo = glossary_repo
    app.state.glossary_service = glossary_service

    impact_service = ImpactService(falkor=falkor, binding_repo=binding_repo)
    app.state.impact_service = impact_service

    dashboard_service = DashboardService(
        falkor=falkor,
        ontology=ontology_service,
        project=project_service,
        binding_repo=binding_repo,
        alignment_repo=alignment_repo,
        glossary_repo=glossary_repo,
        prov=prov_service,
    )
    app.state.dashboard_service = dashboard_service

    catalog_repo = CatalogRepo(sqlite_path=SQLITE_PATH)
    await catalog_repo.init_schema()
    catalog_service = CatalogService(repo=catalog_repo, prov=prov_service)
    app.state.catalog_repo = catalog_repo
    app.state.catalog_service = catalog_service

    lineage_service = LineageService(
        falkor=falkor, binding_repo=binding_repo, prov=prov_service
    )
    app.state.lineage_service = lineage_service

    authoring_assistant = AuthoringAssistantAgent(
        config=config, llm=llm, ontology=ontology_service
    )
    app.state.authoring_assistant = authoring_assistant

    try:
        yield
    finally:
        await falkor.close()


def create_app() -> FastAPI:
    settings = get_settings()
    # Fail fast if JWT secret is still the dev default outside DEBUG mode.
    if settings.env.lower() in {"prod", "production"} and settings.jwt_secret == "dev-only-change-me":
        raise RuntimeError(
            "JWT_SECRET is still the dev default. Set a strong secret before running in production."
        )

    app = FastAPI(
        title="Semantic Utility — Ontology Manager",
        version="0.1.0",
        lifespan=lifespan,
    )
    origins = [o.strip() for o in settings.backend_cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Actor",
            "X-Role",
            "X-Requested-With",
        ],
        max_age=600,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        limits={
            "/api/v1/query/": (30, 60.0),          # NL + Cypher: 30 req/min
            "/api/v1/alignments/suggestions": (20, 60.0),
            "/api/v1/alignments/embed": (5, 60.0),
            "/api/v1/ontologies/import": (10, 60.0),
        },
        trust_forwarded_for=settings.trust_forwarded_for,
    )
    app.include_router(api_router, prefix="/api/v1")
    # Duplicate health at root for docker healthcheck simplicity.
    app.include_router(api_router, prefix="")
    return app


app = create_app()


if __name__ == "__main__":
    # Direct-run entrypoint — lets you start the backend with
    # `python -m app.main` (or `python backend/app/main.py`) without
    # docker-compose or the Makefile.
    #
    # Environment overrides: HOST, PORT, RELOAD ("1"/"true" to enable).
    import os

    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    reload = os.environ.get("RELOAD", "0").lower() in {"1", "true", "yes", "on"}
    log_level = os.environ.get("LOG_LEVEL", "info").lower()

    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=reload,
        log_level=log_level,
    )
