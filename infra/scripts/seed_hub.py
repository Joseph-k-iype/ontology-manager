"""Idempotent seed script.

Loads the ontologies listed under `ontologies.seeds` in config.yaml into
FalkorDB. Safe to re-run; creates ontology rows only when missing and skips
graphs that already have content.

Run via:   make seed
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.config import get_config, get_settings
from app.core.exceptions import ConflictError
from app.core.logging import configure_logging, get_logger
from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService

log = get_logger(__name__)


async def _seed() -> None:
    settings = get_settings()
    config = get_config()
    configure_logging(settings.log_level)

    falkor = FalkorClient(
        host=settings.falkor_host,
        port=settings.falkor_port,
        password=settings.falkor_password or None,
    )
    await falkor.connect()

    sqlite_path = Path("/app/data/semantic.db")
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    svc = OntologyService(falkor=falkor, sqlite_path=sqlite_path)
    await svc.init_db()

    # Resolve paths relative to /app (docker mount) or the repo root (host).
    search_roots = [Path("/app"), Path(__file__).resolve().parents[2]]

    for seed in config.ontologies.seeds:
        ttl_path: Path | None = None
        for root in search_roots:
            cand = root / seed.file
            if cand.exists():
                ttl_path = cand
                break
        if ttl_path is None:
            log.warning("seed.missing_file", slug=seed.slug, file=seed.file)
            continue

        try:
            existing = await svc.get_by_slug(seed.slug)
            stats = await svc.stats(seed.slug)
            if stats.classes + stats.individuals > 0:
                log.info("seed.skip", slug=seed.slug, reason="already_populated")
                continue
            log.info("seed.reingest", slug=seed.slug)
            # Wipe the graph to give a clean re-import.
            await falkor.drop_graph(existing.graph_key())
        except Exception:
            # Not yet created; fall through to import.
            pass

        log.info("seed.importing", slug=seed.slug, file=str(ttl_path))
        data = ttl_path.read_bytes()
        try:
            await svc.import_rdf(
                slug=seed.slug,
                role=seed.role,
                hub_slug=None,
                rdf_bytes=data,
                format="turtle",
                source=str(ttl_path),
                label=seed.label,
            )
        except ConflictError:
            # Metadata row already present (see above), just re-import graph data.
            from rdflib import Graph

            g = Graph()
            g.parse(source=str(ttl_path), format="turtle")
            from app.rdf_bridge.mapper import RDFToLPGMapper

            mapper = RDFToLPGMapper(falkor)
            await mapper.import_graph(f"onto:{seed.slug}", g, source=str(ttl_path))
        log.info("seed.done", slug=seed.slug)

    await falkor.close()


if __name__ == "__main__":
    asyncio.run(_seed())
