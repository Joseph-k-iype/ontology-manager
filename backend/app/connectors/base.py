"""Common connector protocol.

Each source connector exposes a small, deterministic surface so the
binding materialiser doesn't care which database it's talking to. The
heavy-weight driver imports happen inside each concrete implementation,
so the project boots without any driver installed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ColumnInfo:
    """One column discovered during schema introspection."""

    name: str
    sql_type: str
    # Best-effort XSD mapping — connectors fill this in so the mapping
    # wizard and materialiser can propose predicate datatypes.
    xsd_datatype: str | None = None
    nullable: bool = True
    primary_key: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "sqlType": self.sql_type,
            "xsdDatatype": self.xsd_datatype,
            "nullable": self.nullable,
            "primaryKey": self.primary_key,
        }


@dataclass
class SchemaInfo:
    """Introspection result for one table.

    `row_count` is approximate; some connectors will return -1 when the
    cost of a COUNT(*) is prohibitive.
    """

    table: str
    columns: list[ColumnInfo] = field(default_factory=list)
    row_count: int = -1
    sample_rows: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "columns": [c.to_dict() for c in self.columns],
            "rowCount": self.row_count,
            "sampleRows": self.sample_rows,
        }


class Connector(Protocol):
    """Protocol implemented by every source connector.

    `fetch_page` is the one method the materialiser calls in a loop; it
    must return a list of dict rows keyed by column name and the cursor
    to resume from (None when the scan is complete). Connectors must
    never mutate the source — read-only by construction.
    """

    engine: str  # "postgres" | "csv" | "databricks" | "bigquery" | "rest"

    async def introspect(self, *, table: str | None = None) -> list[SchemaInfo]:
        ...

    async def fetch_page(
        self,
        *,
        table: str,
        cursor: Any | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], Any | None]:
        ...
