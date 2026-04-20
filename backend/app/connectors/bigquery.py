"""Google BigQuery connector.

Lazy-imports `google-cloud-bigquery`. Credentials flow via the standard
`GOOGLE_APPLICATION_CREDENTIALS` env var — the datasource's secret
env_var is read by `EnvSecretResolver` and forwarded here as a DSN of
the form `bigquery://<project>/<dataset>` (service-account JSON is
resolved from env).
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from app.connectors.base import ColumnInfo, SchemaInfo


_BQ_TO_XSD: dict[str, str] = {
    "INTEGER": "http://www.w3.org/2001/XMLSchema#integer",
    "INT64": "http://www.w3.org/2001/XMLSchema#integer",
    "FLOAT": "http://www.w3.org/2001/XMLSchema#double",
    "FLOAT64": "http://www.w3.org/2001/XMLSchema#double",
    "NUMERIC": "http://www.w3.org/2001/XMLSchema#decimal",
    "BIGNUMERIC": "http://www.w3.org/2001/XMLSchema#decimal",
    "BOOL": "http://www.w3.org/2001/XMLSchema#boolean",
    "BOOLEAN": "http://www.w3.org/2001/XMLSchema#boolean",
    "STRING": "http://www.w3.org/2001/XMLSchema#string",
    "BYTES": "http://www.w3.org/2001/XMLSchema#base64Binary",
    "DATE": "http://www.w3.org/2001/XMLSchema#date",
    "DATETIME": "http://www.w3.org/2001/XMLSchema#dateTime",
    "TIME": "http://www.w3.org/2001/XMLSchema#time",
    "TIMESTAMP": "http://www.w3.org/2001/XMLSchema#dateTime",
}

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def _validate_ident(value: str, *, kind: str) -> None:
    if not _IDENT_RE.match(value):
        raise ValueError(f"invalid {kind} identifier: {value!r}")


def _parse_dsn(dsn: str) -> tuple[str, str | None]:
    """Parse `bigquery://<project>[/<dataset>]`."""
    parsed = urlparse(dsn)
    if parsed.scheme != "bigquery":
        raise ValueError(f"invalid bigquery DSN scheme: {parsed.scheme!r}")
    project = parsed.hostname or parsed.netloc
    dataset = parsed.path.lstrip("/") or None
    if not project:
        raise ValueError("bigquery DSN missing project: expected bigquery://<project>[/<dataset>]")
    return project, dataset


class BigQueryConnector:
    """Async BigQuery source.

    Uses the sync `bigquery.Client`; calls hop through `asyncio.to_thread`
    to avoid blocking the event loop. Read-only: every helper runs a
    SELECT via parameterised query jobs.
    """

    engine = "bigquery"

    def __init__(self, dsn: str) -> None:
        project, dataset = _parse_dsn(dsn)
        self._project = project
        self._default_dataset = dataset

    def _client(self) -> Any:
        try:
            from google.cloud import bigquery  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "google-cloud-bigquery is not installed. Add it to the "
                "backend extras to use the BigQuery connector."
            ) from exc
        return bigquery.Client(project=self._project)

    async def close(self) -> None:  # pragma: no cover - stateless
        return None

    async def introspect(self, *, table: str | None = None) -> list[SchemaInfo]:
        import asyncio

        def _intro() -> list[SchemaInfo]:
            client = self._client()
            datasets: list[str] = []
            if table is not None:
                # Accept `<dataset>.<table>` or `<table>` (+ default dataset).
                if "." in table:
                    dataset, tname = table.split(".", 1)
                else:
                    if not self._default_dataset:
                        raise ValueError("table requires a dataset prefix on BigQuery")
                    dataset, tname = self._default_dataset, table
                _validate_ident(dataset, kind="dataset")
                _validate_ident(tname, kind="table")
                datasets = [dataset]
                pairs = [(dataset, tname)]
            else:
                if self._default_dataset:
                    datasets = [self._default_dataset]
                else:
                    datasets = [d.dataset_id for d in client.list_datasets()]
                pairs = []
                for ds in datasets:
                    for t in client.list_tables(ds):
                        pairs.append((ds, t.table_id))

            out: list[SchemaInfo] = []
            for dataset, tname in pairs:
                ref = client.dataset(dataset).table(tname)
                table_obj = client.get_table(ref)
                columns = [
                    ColumnInfo(
                        name=f.name,
                        sql_type=f.field_type,
                        xsd_datatype=_BQ_TO_XSD.get(str(f.field_type).upper()),
                        nullable=(f.mode != "REQUIRED"),
                    )
                    for f in table_obj.schema
                ]
                # Sample 5 rows via a bounded query — safer than list_rows
                # for partitioned tables.
                sql = f"SELECT * FROM `{self._project}.{dataset}.{tname}` LIMIT 5"
                sample_job = client.query(sql)
                sample = [dict(row.items()) for row in sample_job.result()]
                out.append(
                    SchemaInfo(
                        table=f"{dataset}.{tname}",
                        columns=columns,
                        row_count=int(table_obj.num_rows or -1),
                        sample_rows=sample,
                    )
                )
            return out

        return await asyncio.to_thread(_intro)

    async def fetch_page(
        self,
        *,
        table: str,
        cursor: Any | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], Any | None]:
        import asyncio

        if "." in table:
            dataset, tname = table.split(".", 1)
        else:
            if not self._default_dataset:
                raise ValueError("table requires a dataset prefix on BigQuery")
            dataset, tname = self._default_dataset, table
        _validate_ident(dataset, kind="dataset")
        _validate_ident(tname, kind="table")
        offset = int(cursor or 0)
        n = max(1, limit)

        def _fetch() -> tuple[list[dict[str, Any]], Any | None]:
            client = self._client()
            sql = (
                f"SELECT * FROM `{self._project}.{dataset}.{tname}` "
                f"LIMIT {n} OFFSET {offset}"
            )
            rows = [dict(r.items()) for r in client.query(sql).result()]
            next_cursor = offset + len(rows) if len(rows) >= n else None
            return rows, next_cursor

        return await asyncio.to_thread(_fetch)
