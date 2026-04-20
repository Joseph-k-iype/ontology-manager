"""Pulls source rows via a Connector and upserts :Individual nodes.

The materializer is connector-agnostic: it asks the Connector for
pages of rows, renders IRIs from the binding's `iri_template`, then
issues a MERGE per row against the Falkor graph that owns the bound
class. PROV-O activity emission is the caller's responsibility — the
materializer stays narrow.

Modes:
- materialize: write every property from the binding's predicate list.
- hybrid: write iri + label only (everything else is fetched virtually).
- virtual: no-op — the nl2query agent handles these at query time.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from app.bindings.models import Binding, BindingMode, IngestStatus
from app.connectors.base import Connector
from app.falkor.client import FalkorClient

log = logging.getLogger(__name__)


_TEMPLATE_VAR = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def render_iri(template: str, row: dict[str, Any]) -> str:
    """Substitute `{column}` placeholders from the row.

    Missing keys raise KeyError so the caller can fail the run with a
    precise error rather than silently mis-key individuals.
    """

    def repl(m: re.Match[str]) -> str:
        key = m.group(1)
        if key not in row or row[key] is None:
            raise KeyError(f"iri_template references missing/null column {key!r}")
        return str(row[key])

    return _TEMPLATE_VAR.sub(repl, template)


@dataclass
class MaterializeResult:
    rows_seen: int
    rows_upserted: int
    status: IngestStatus
    error: str | None = None


class BindingMaterializer:
    """Materialise one binding's rows into :Individual nodes.

    Keeps no persistent state — callers instantiate it per run with
    the correct connector + falkor client and call `run()`.
    """

    def __init__(self, falkor: FalkorClient, page_size: int = 500) -> None:
        self._falkor = falkor
        self._page_size = page_size

    async def run(
        self,
        binding: Binding,
        connector: Connector,
        graph_key: str,
        *,
        max_rows: int | None = None,
    ) -> MaterializeResult:
        """Execute one full materialisation pass.

        `graph_key` is the FalkorDB key for the ontology that owns the
        bound class (e.g. "onto:clinical-care"). `max_rows` caps the
        total rows read, useful for tests and demos.
        """

        if binding.mode is BindingMode.VIRTUAL:
            # Virtual bindings are handled at query time — nothing to do here.
            return MaterializeResult(
                rows_seen=0, rows_upserted=0, status=IngestStatus.OK
            )

        write_full = binding.mode is BindingMode.MATERIALIZE
        rows_seen = 0
        rows_upserted = 0
        cursor: Any | None = None

        try:
            while True:
                if max_rows is not None and rows_seen >= max_rows:
                    break
                limit = self._page_size
                if max_rows is not None:
                    limit = min(limit, max_rows - rows_seen)
                page, cursor = await connector.fetch_page(
                    table=binding.table, cursor=cursor, limit=limit
                )
                if not page:
                    break
                for row in page:
                    rows_seen += 1
                    iri = render_iri(binding.iri_template, row)
                    label = (
                        str(row.get(binding.label_column))
                        if binding.label_column
                        and row.get(binding.label_column) is not None
                        else None
                    )
                    await self._upsert_individual(
                        graph_key=graph_key,
                        iri=iri,
                        class_iri=binding.class_iri,
                        label=label,
                        row=row if write_full else {},
                        predicates=binding.predicates if write_full else [],
                    )
                    rows_upserted += 1
                if cursor is None:
                    break
        except KeyError as exc:
            log.warning("materializer.template_error %s", exc)
            return MaterializeResult(
                rows_seen=rows_seen,
                rows_upserted=rows_upserted,
                status=IngestStatus.FAILED,
                error=str(exc),
            )
        except Exception as exc:  # pragma: no cover - surfaced upstream
            log.exception("materializer.run_failed")
            return MaterializeResult(
                rows_seen=rows_seen,
                rows_upserted=rows_upserted,
                status=IngestStatus.FAILED,
                error=f"{type(exc).__name__}: {exc}",
            )

        return MaterializeResult(
            rows_seen=rows_seen,
            rows_upserted=rows_upserted,
            status=IngestStatus.OK,
        )

    async def _upsert_individual(
        self,
        *,
        graph_key: str,
        iri: str,
        class_iri: str,
        label: str | None,
        row: dict[str, Any],
        predicates: list[Any],
    ) -> None:
        # Shell the class so INSTANCE_OF has something to point at even
        # when the ontology only declares it as a parent IRI on a user
        # axiom.
        await self._falkor.query(
            graph_key,
            "MERGE (c:Class {iri: $iri})",
            {"iri": class_iri},
        )
        await self._falkor.query(
            graph_key,
            """
            MERGE (i:Individual {iri: $iri})
            SET i.label = $label,
                i.materialized = true
            WITH i
            MATCH (c:Class {iri: $class_iri})
            MERGE (i)-[r:INSTANCE_OF]->(c)
            ON CREATE SET r.source = 'binding'
            RETURN i.iri AS iri
            """,
            {"iri": iri, "label": label, "class_iri": class_iri},
        )
        # In materialize mode write each declared predicate as an inline
        # literal property. We keep it deliberately simple — nested joins
        # are not in v1 scope.
        for p in predicates:
            col = p.column
            if col not in row:
                continue
            value = row[col]
            if value is None:
                continue
            prop_key = _safe_prop_key(p.predicate)
            await self._falkor.query(
                graph_key,
                f"MATCH (i:Individual {{iri: $iri}}) SET i.`{prop_key}` = $value",
                {"iri": iri, "value": _to_primitive(value)},
            )


_SAFE_PROP_CHARS = re.compile(r"[^A-Za-z0-9_]")


def _safe_prop_key(predicate_iri: str) -> str:
    """Turn a predicate IRI into a property-key name.

    Bindings write property values on the Individual node keyed by the
    predicate's local name. The mapper (Phase 2) owns full RDF round-
    tripping; binding-materialised individuals are a cache and aren't
    required to be lossless.
    """

    local = (
        predicate_iri.rsplit("#", 1)[-1]
        if "#" in predicate_iri
        else predicate_iri.rsplit("/", 1)[-1]
    )
    cleaned = _SAFE_PROP_CHARS.sub("_", local)
    return cleaned or "value"


def _to_primitive(value: Any) -> Any:
    """Coerce DB-specific scalars to JSON-safe primitives for Falkor."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return str(value)
