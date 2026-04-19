"""Thin async wrapper around `falkordb-py`.

Every Cypher call in the app goes through here so we have a single place to
add retries, logging, timeouts, and parameter validation.
"""

from __future__ import annotations

from typing import Any

from falkordb.asyncio import FalkorDB

from app.core.logging import get_logger
from app.falkor.cypher_builder import sanitize_label

log = get_logger(__name__)


class FalkorClient:
    """Connection-pool-per-graph FalkorDB client."""

    def __init__(self, host: str, port: int, password: str | None = None) -> None:
        self._host = host
        self._port = port
        self._password = password or None
        self._db: FalkorDB | None = None

    async def connect(self) -> None:
        self._db = FalkorDB(host=self._host, port=self._port, password=self._password)
        # Touch the default graph to force a real connection / fail fast.
        await self.query("system", "RETURN 1")
        log.info("falkordb.connected", host=self._host, port=self._port)

    async def close(self) -> None:
        if self._db is not None:
            # falkordb-py owns its underlying redis connection pool; closing is best-effort.
            try:
                await self._db.connection.aclose()  # type: ignore[attr-defined]
            except Exception:
                pass
            self._db = None

    def _require(self) -> FalkorDB:
        if self._db is None:
            raise RuntimeError("FalkorClient not connected; call connect() first")
        return self._db

    async def query(
        self,
        graph: str,
        cypher: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: int | None = None,
    ) -> list[dict[str, Any]]:
        """Run a Cypher query against `graph` and return a list of row dicts."""
        db = self._require()
        g = db.select_graph(graph)
        log.debug("falkordb.query", graph=graph, cypher=cypher, params=params)
        result = await g.query(cypher, params or {}, timeout=timeout or 0)
        # FalkorDB returns column-major; convert to row dicts for downstream ease.
        headers = list(result.header or [])
        rows: list[dict[str, Any]] = []
        for row in result.result_set:
            rows.append({h[1]: v for h, v in zip(headers, row, strict=True)})
        return rows

    async def graph_keys(self) -> list[str]:
        """List all graph keys currently in FalkorDB."""
        db = self._require()
        keys = await db.list_graphs()
        return list(keys or [])

    async def ensure_indexes(self, graph: str, labels: list[str]) -> None:
        """Idempotently ensure label-on-iri indexes exist (RDF_LPG_MAPPING.md §20).

        Labels are run through `sanitize_label` so a malicious caller cannot
        inject Cypher through the label string.
        """
        for label in labels:
            safe = sanitize_label(label)
            try:
                await self.query(graph, f"CREATE INDEX FOR (n:{safe}) ON (n.iri)")
            except Exception as exc:
                # FalkorDB raises on duplicate index; treat as no-op.
                msg = str(exc).lower()
                if "already" not in msg and "exist" not in msg:
                    log.warning("falkordb.index.create_failed", graph=graph, label=label, err=str(exc))

    async def drop_graph(self, graph: str) -> None:
        """Delete a named graph entirely. Used by reset-dev and version cleanup."""
        db = self._require()
        try:
            await db.select_graph(graph).delete()
        except Exception as exc:
            log.debug("falkordb.drop.noop", graph=graph, err=str(exc))
