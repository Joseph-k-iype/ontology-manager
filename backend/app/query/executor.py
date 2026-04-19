"""Cypher executor — runs a validated query against a named graph."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.falkor.client import FalkorClient


@dataclass
class QueryResult:
    cypher: str
    rows: list[dict[str, Any]]
    row_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "cypher": self.cypher,
            "rows": self.rows,
            "rowCount": self.row_count,
        }


class CypherExecutor:
    def __init__(self, falkor: FalkorClient) -> None:
        self._falkor = falkor

    async def run(
        self,
        graph_key: str,
        cypher: str,
        *,
        timeout_seconds: int,
    ) -> QueryResult:
        rows = await self._falkor.query(
            graph_key, cypher, timeout=timeout_seconds * 1000
        )
        return QueryResult(cypher=cypher, rows=rows, row_count=len(rows))
