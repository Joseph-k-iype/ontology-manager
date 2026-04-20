"""CSV-file connector.

Uses the stdlib `csv` module — no driver install required. The whole
file is read into memory on first call; that's acceptable for the CSV
fixture-upload use case. For large CSV uploads the connector would
stream; we deliberately keep v1 simple.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from app.connectors.base import ColumnInfo, SchemaInfo


def _infer_xsd(value: str) -> str:
    """Very small XSD-type sniffer. Keeps the mapping wizard helpful.

    We never guess dates from integers — returns xsd:string by default.
    """

    if value == "":
        return "http://www.w3.org/2001/XMLSchema#string"
    try:
        int(value)
        return "http://www.w3.org/2001/XMLSchema#integer"
    except ValueError:
        pass
    try:
        float(value)
        return "http://www.w3.org/2001/XMLSchema#decimal"
    except ValueError:
        pass
    if value.lower() in {"true", "false"}:
        return "http://www.w3.org/2001/XMLSchema#boolean"
    return "http://www.w3.org/2001/XMLSchema#string"


class CSVConnector:
    """Read-only CSV source. `path` is the uploaded file on disk."""

    engine = "csv"

    def __init__(self, path: Path | str, *, primary_key: str | None = None) -> None:
        self._path = Path(path)
        self._primary_key = primary_key

    def _read_all(self) -> list[dict[str, Any]]:
        with self._path.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            return [dict(r) for r in reader]

    async def introspect(self, *, table: str | None = None) -> list[SchemaInfo]:
        rows = self._read_all()
        if not rows:
            return [SchemaInfo(table=self._path.stem, columns=[], row_count=0)]
        headers = list(rows[0].keys())
        # Pick a type per column by majority sniff over the first 50 rows.
        columns: list[ColumnInfo] = []
        sample = rows[:50]
        for h in headers:
            types = [_infer_xsd(str(r.get(h, "") or "")) for r in sample]
            dtype = max(set(types), key=types.count) if types else None
            columns.append(
                ColumnInfo(
                    name=h,
                    sql_type="TEXT",
                    xsd_datatype=dtype,
                    primary_key=(self._primary_key == h),
                )
            )
        return [
            SchemaInfo(
                table=self._path.stem,
                columns=columns,
                row_count=len(rows),
                sample_rows=rows[:5],
            )
        ]

    async def fetch_page(
        self,
        *,
        table: str,
        cursor: Any | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], Any | None]:
        rows = self._read_all()
        start = int(cursor or 0)
        end = start + max(1, limit)
        slice_ = rows[start:end]
        next_cursor = end if end < len(rows) else None
        return slice_, next_cursor
