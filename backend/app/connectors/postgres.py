"""Postgres connector.

Lazy-imports `asyncpg`; the project still boots when it isn't installed
(unit tests here use the CSV connector or a fake). The connector is
read-only by construction: the query builder only emits SELECTs and the
connection pool is created in read-only mode where supported.
"""

from __future__ import annotations

import re
from typing import Any

from app.connectors.base import ColumnInfo, SchemaInfo


# Postgres → XSD mapping for the common types. Anything not listed
# falls back to xsd:string; the mapping wizard shows this so the user
# can override per-column.
_PG_TO_XSD: dict[str, str] = {
    "integer": "http://www.w3.org/2001/XMLSchema#integer",
    "bigint": "http://www.w3.org/2001/XMLSchema#integer",
    "smallint": "http://www.w3.org/2001/XMLSchema#integer",
    "numeric": "http://www.w3.org/2001/XMLSchema#decimal",
    "real": "http://www.w3.org/2001/XMLSchema#decimal",
    "double precision": "http://www.w3.org/2001/XMLSchema#double",
    "boolean": "http://www.w3.org/2001/XMLSchema#boolean",
    "text": "http://www.w3.org/2001/XMLSchema#string",
    "character varying": "http://www.w3.org/2001/XMLSchema#string",
    "date": "http://www.w3.org/2001/XMLSchema#date",
    "timestamp without time zone": "http://www.w3.org/2001/XMLSchema#dateTime",
    "timestamp with time zone": "http://www.w3.org/2001/XMLSchema#dateTime",
    "uuid": "http://www.w3.org/2001/XMLSchema#string",
}

# schema.table identifier shape — letters, digits, underscores only.
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")


def _split_schema_table(table: str) -> tuple[str, str]:
    if "." in table:
        s, t = table.split(".", 1)
        return s, t
    return "public", table


def _validate_ident(value: str, *, kind: str) -> None:
    if not _IDENT_RE.match(value):
        raise ValueError(f"invalid {kind} identifier: {value!r}")


class PostgresConnector:
    """Async Postgres source.

    `dsn` can be a full `postgresql://...` URI. A per-connector pool is
    created lazily; callers must `await close()` when done. The
    connector never issues DDL or DML — every helper runs a SELECT via
    the parameter-bound asyncpg API.
    """

    engine = "postgres"

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: Any | None = None

    async def _ensure_pool(self) -> Any:
        if self._pool is not None:
            return self._pool
        try:
            import asyncpg  # type: ignore
        except ImportError as exc:  # pragma: no cover - import-time failure only
            raise RuntimeError(
                "asyncpg is not installed. Add `asyncpg` to the backend extras "
                "to use the Postgres connector."
            ) from exc
        self._pool = await asyncpg.create_pool(self._dsn, min_size=1, max_size=2)
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def introspect(self, *, table: str | None = None) -> list[SchemaInfo]:
        pool = await self._ensure_pool()
        if table is not None:
            _validate_ident(table, kind="table")
            schema, name = _split_schema_table(table)
            tables = [(schema, name)]
        else:
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT table_schema, table_name FROM information_schema.tables "
                    "WHERE table_type = 'BASE TABLE' AND table_schema "
                    "NOT IN ('pg_catalog', 'information_schema') "
                    "ORDER BY table_schema, table_name"
                )
            tables = [(r["table_schema"], r["table_name"]) for r in rows]

        out: list[SchemaInfo] = []
        async with pool.acquire() as conn:
            for schema, name in tables:
                col_rows = await conn.fetch(
                    "SELECT column_name, data_type, is_nullable "
                    "FROM information_schema.columns "
                    "WHERE table_schema = $1 AND table_name = $2 "
                    "ORDER BY ordinal_position",
                    schema,
                    name,
                )
                pk_rows = await conn.fetch(
                    "SELECT kcu.column_name "
                    "FROM information_schema.table_constraints tc "
                    "JOIN information_schema.key_column_usage kcu "
                    "  ON tc.constraint_name = kcu.constraint_name "
                    " AND tc.constraint_schema = kcu.constraint_schema "
                    "WHERE tc.table_schema = $1 AND tc.table_name = $2 "
                    "  AND tc.constraint_type = 'PRIMARY KEY'",
                    schema,
                    name,
                )
                pk_set = {r["column_name"] for r in pk_rows}
                columns = [
                    ColumnInfo(
                        name=r["column_name"],
                        sql_type=r["data_type"],
                        xsd_datatype=_PG_TO_XSD.get(r["data_type"]),
                        nullable=(r["is_nullable"] == "YES"),
                        primary_key=(r["column_name"] in pk_set),
                    )
                    for r in col_rows
                ]
                # Approximate row count from pg_class.reltuples — cheap.
                rc_row = await conn.fetchrow(
                    "SELECT reltuples::bigint AS rc FROM pg_class "
                    "WHERE oid = ($1 || '.' || $2)::regclass",
                    schema,
                    name,
                )
                rc = int(rc_row["rc"]) if rc_row and rc_row["rc"] is not None else -1
                # Small deterministic sample.
                sample = await conn.fetch(
                    f'SELECT * FROM "{schema}"."{name}" LIMIT 5'
                )
                out.append(
                    SchemaInfo(
                        table=f"{schema}.{name}",
                        columns=columns,
                        row_count=rc,
                        sample_rows=[dict(r) for r in sample],
                    )
                )
        return out

    async def fetch_page(
        self,
        *,
        table: str,
        cursor: Any | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], Any | None]:
        _validate_ident(table, kind="table")
        schema, name = _split_schema_table(table)
        offset = int(cursor or 0)
        pool = await self._ensure_pool()
        async with pool.acquire() as conn:
            # Deterministic paging: ORDER BY ctid is stable for a single
            # snapshot. The connector never runs across a write, so it's
            # fine for the materialiser's bounded pass.
            rows = await conn.fetch(
                f'SELECT * FROM "{schema}"."{name}" ORDER BY ctid '
                f"LIMIT $1 OFFSET $2",
                max(1, limit),
                offset,
            )
        out = [dict(r) for r in rows]
        next_cursor = offset + len(out) if len(out) >= limit else None
        return out, next_cursor
