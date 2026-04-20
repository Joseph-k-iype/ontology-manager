"""Databricks SQL connector.

Lazy-imports `databricks-sql-connector`; the project still boots when
it isn't installed. Authenticates with a Personal Access Token (PAT)
passed through the datasource secret. Unity Catalog metadata is
exposed via `information_schema` the same way Postgres does it, so the
introspection path is almost identical.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.connectors.base import ColumnInfo, SchemaInfo


# Databricks SQL → XSD mapping. Unmapped types fall back to xsd:string.
_DBX_TO_XSD: dict[str, str] = {
    "INT": "http://www.w3.org/2001/XMLSchema#integer",
    "INTEGER": "http://www.w3.org/2001/XMLSchema#integer",
    "BIGINT": "http://www.w3.org/2001/XMLSchema#integer",
    "SMALLINT": "http://www.w3.org/2001/XMLSchema#integer",
    "TINYINT": "http://www.w3.org/2001/XMLSchema#integer",
    "DECIMAL": "http://www.w3.org/2001/XMLSchema#decimal",
    "DOUBLE": "http://www.w3.org/2001/XMLSchema#double",
    "FLOAT": "http://www.w3.org/2001/XMLSchema#float",
    "BOOLEAN": "http://www.w3.org/2001/XMLSchema#boolean",
    "STRING": "http://www.w3.org/2001/XMLSchema#string",
    "DATE": "http://www.w3.org/2001/XMLSchema#date",
    "TIMESTAMP": "http://www.w3.org/2001/XMLSchema#dateTime",
}

# catalog.schema.table (three-part) or schema.table (two-part).
_IDENT_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*"
    r"(\.[A-Za-z_][A-Za-z0-9_]*){0,2}$"
)


def _split_table(table: str) -> tuple[str | None, str, str]:
    parts = table.split(".")
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        return None, parts[0], parts[1]
    return None, "default", parts[0]


def _validate_ident(value: str, *, kind: str) -> None:
    if not _IDENT_RE.match(value):
        raise ValueError(f"invalid {kind} identifier: {value!r}")


def _parse_dsn(dsn: str) -> dict[str, Any]:
    """Parse a `databricks://token:<pat>@<host>/<http_path>?catalog=...` DSN."""
    parsed = urlparse(dsn)
    if parsed.scheme != "databricks":
        raise ValueError(f"invalid databricks DSN scheme: {parsed.scheme!r}")
    token = parsed.password or ""
    hostname = parsed.hostname or ""
    http_path = parsed.path or ""
    qs = parse_qs(parsed.query)
    catalog = qs.get("catalog", [None])[0]
    schema = qs.get("schema", [None])[0]
    return {
        "server_hostname": hostname,
        "http_path": http_path,
        "access_token": token,
        "catalog": catalog,
        "schema": schema,
    }


class DatabricksConnector:
    """Async Databricks SQL source.

    The underlying `databricks-sql-connector` client is synchronous; we
    run each statement in a thread via `asyncio.to_thread` so the event
    loop stays responsive. Strictly read-only — all helpers issue a
    SELECT via the parameterised cursor.
    """

    engine = "databricks"

    def __init__(self, dsn: str) -> None:
        self._params = _parse_dsn(dsn)

    def _connect(self) -> Any:
        try:
            from databricks import sql  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "databricks-sql-connector is not installed. Add it to the "
                "backend extras to use the Databricks connector."
            ) from exc
        return sql.connect(
            server_hostname=self._params["server_hostname"],
            http_path=self._params["http_path"],
            access_token=self._params["access_token"],
        )

    async def close(self) -> None:  # pragma: no cover - stateless client
        return None

    async def introspect(self, *, table: str | None = None) -> list[SchemaInfo]:
        import asyncio

        def _introspect_sync() -> list[SchemaInfo]:
            conn = self._connect()
            try:
                cur = conn.cursor()
                tables: list[tuple[str | None, str, str]] = []
                if table is not None:
                    _validate_ident(table, kind="table")
                    tables.append(_split_table(table))
                else:
                    catalog = self._params.get("catalog")
                    where = "WHERE table_type = 'MANAGED' OR table_type = 'EXTERNAL'"
                    if catalog:
                        cur.execute(
                            f"SELECT table_catalog, table_schema, table_name "
                            f"FROM {catalog}.information_schema.tables {where} "
                            f"ORDER BY table_schema, table_name"
                        )
                    else:
                        cur.execute(
                            "SELECT table_catalog, table_schema, table_name "
                            "FROM information_schema.tables " + where + " "
                            "ORDER BY table_schema, table_name"
                        )
                    for r in cur.fetchall():
                        tables.append((r[0], r[1], r[2]))

                out: list[SchemaInfo] = []
                for cat, schema, name in tables:
                    prefix = f"{cat}." if cat else ""
                    cur.execute(
                        f"SELECT column_name, data_type, is_nullable "
                        f"FROM {prefix}information_schema.columns "
                        f"WHERE table_schema = '{schema}' AND table_name = '{name}' "
                        f"ORDER BY ordinal_position"
                    )
                    cols = cur.fetchall()
                    columns = [
                        ColumnInfo(
                            name=r[0],
                            sql_type=str(r[1]),
                            xsd_datatype=_DBX_TO_XSD.get(str(r[1]).upper()),
                            nullable=(r[2] == "YES"),
                        )
                        for r in cols
                    ]
                    cur.execute(
                        f'SELECT * FROM {prefix}"{schema}"."{name}" LIMIT 5'
                    )
                    sample_cols = [d[0] for d in cur.description]
                    sample = [dict(zip(sample_cols, row)) for row in cur.fetchall()]
                    out.append(
                        SchemaInfo(
                            table=f"{prefix}{schema}.{name}",
                            columns=columns,
                            row_count=-1,  # COUNT(*) is expensive on lakehouse
                            sample_rows=sample,
                        )
                    )
                return out
            finally:
                conn.close()

        return await asyncio.to_thread(_introspect_sync)

    async def fetch_page(
        self,
        *,
        table: str,
        cursor: Any | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], Any | None]:
        import asyncio

        _validate_ident(table, kind="table")
        offset = int(cursor or 0)
        cat, schema, name = _split_table(table)
        prefix = f"{cat}." if cat else ""

        def _fetch_sync() -> tuple[list[dict[str, Any]], Any | None]:
            conn = self._connect()
            try:
                cur = conn.cursor()
                cur.execute(
                    f'SELECT * FROM {prefix}"{schema}"."{name}" '
                    f"LIMIT {max(1, limit)} OFFSET {offset}"
                )
                sample_cols = [d[0] for d in cur.description]
                rows = [dict(zip(sample_cols, row)) for row in cur.fetchall()]
                next_cursor = offset + len(rows) if len(rows) >= limit else None
                return rows, next_cursor
            finally:
                conn.close()

        return await asyncio.to_thread(_fetch_sync)
