"""REST / OpenAPI connector.

Treats a REST endpoint as a virtual table. The DSN is
`rest+<protocol>://<host>[:port]/<path>?auth=bearer&token_env=REST_PAT`
and each "table" is the path template relative to the host. The
connector fetches JSON pages and flattens them to dict rows.

We deliberately keep this simple: JMESPath / advanced selectors live in
a future version. For v2, a REST binding maps one `resource_path` to
one ontology class, and the JSON response must be a list of objects or
a `{ items: [...] }` shape.
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.connectors.base import ColumnInfo, SchemaInfo


_PAGE_KEYS = ("items", "results", "data", "rows")


def _flatten_value(v: Any) -> Any:
    """Coerce a JSON value to a simple scalar suitable for a dict row.

    Lists and nested objects survive as-is; the materialiser stringifies
    anything it can't store inline on the node.
    """
    return v


def _extract_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in _PAGE_KEYS:
            if key in payload and isinstance(payload[key], list):
                return [x for x in payload[key] if isinstance(x, dict)]
        return [payload]
    return []


_ALLOWED_PATH_RE = re.compile(r"^[A-Za-z0-9_\-./{}]+$")


def _validate_path(path: str) -> None:
    if not _ALLOWED_PATH_RE.match(path):
        raise ValueError(f"invalid REST resource path: {path!r}")


class RESTConnector:
    """Read-only REST source.

    The DSN is parsed for:
      - scheme: rest+http | rest+https
      - host/port/root path
      - query string: `auth=bearer|basic|none`, `token_env=<var>` for
        bearer, and `page_param=<name>` (default `page`) for paginated
        APIs.
    """

    engine = "rest"

    def __init__(self, dsn: str) -> None:
        parsed = urlparse(dsn)
        if not parsed.scheme.startswith("rest+"):
            raise ValueError(f"invalid REST DSN scheme: {parsed.scheme!r}")
        self._base_scheme = parsed.scheme[len("rest+"):]
        if self._base_scheme not in ("http", "https"):
            raise ValueError(
                f"REST connector only supports http/https, got {self._base_scheme!r}"
            )
        self._host = parsed.hostname or "localhost"
        self._port = parsed.port
        self._root = parsed.path.rstrip("/")
        qs = parse_qs(parsed.query)
        self._auth = (qs.get("auth", ["none"])[0] or "none").lower()
        self._token_env = qs.get("token_env", [None])[0]
        self._page_param = qs.get("page_param", ["page"])[0] or "page"
        self._limit_param = qs.get("limit_param", ["limit"])[0] or "limit"

    def _base(self) -> str:
        host = self._host if self._port is None else f"{self._host}:{self._port}"
        return f"{self._base_scheme}://{host}{self._root}"

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._auth == "bearer" and self._token_env:
            token = os.environ.get(self._token_env)
            if token:
                headers["Authorization"] = f"Bearer {token}"
        return headers

    async def close(self) -> None:  # pragma: no cover - stateless
        return None

    async def _fetch_json(self, path: str, *, params: dict[str, Any]) -> Any:
        try:
            import httpx  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "httpx is not installed. Add it to the backend extras "
                "to use the REST connector."
            ) from exc
        url = f"{self._base()}/{path.lstrip('/')}"
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, params=params, headers=self._headers())
            resp.raise_for_status()
            return resp.json()

    async def introspect(self, *, table: str | None = None) -> list[SchemaInfo]:
        if table is None:
            raise ValueError(
                "REST connector requires an explicit resource path "
                "(e.g. '/v1/customers') as the table"
            )
        _validate_path(table)
        payload = await self._fetch_json(
            table, params={self._limit_param: 5}
        )
        items = _extract_items(payload)
        columns_set: dict[str, str] = {}
        for item in items:
            for k, v in item.items():
                if k in columns_set:
                    continue
                columns_set[k] = _infer_xsd(v)
        columns = [
            ColumnInfo(name=k, sql_type="json", xsd_datatype=dtype)
            for k, dtype in columns_set.items()
        ]
        return [
            SchemaInfo(
                table=table,
                columns=columns,
                row_count=-1,  # most REST APIs don't advertise a total
                sample_rows=items[:5],
            )
        ]

    async def fetch_page(
        self,
        *,
        table: str,
        cursor: Any | None,
        limit: int,
    ) -> tuple[list[dict[str, Any]], Any | None]:
        _validate_path(table)
        page = int(cursor or 1)  # REST pagination is 1-based by convention
        payload = await self._fetch_json(
            table,
            params={self._page_param: page, self._limit_param: max(1, limit)},
        )
        items = _extract_items(payload)
        next_cursor = (page + 1) if len(items) >= limit else None
        return items, next_cursor


def _infer_xsd(value: Any) -> str:
    if isinstance(value, bool):
        return "http://www.w3.org/2001/XMLSchema#boolean"
    if isinstance(value, int):
        return "http://www.w3.org/2001/XMLSchema#integer"
    if isinstance(value, float):
        return "http://www.w3.org/2001/XMLSchema#decimal"
    return "http://www.w3.org/2001/XMLSchema#string"
