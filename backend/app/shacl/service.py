"""SHACL validation service.

Shapes are authored as a single TTL document per ontology, stored in SQLite
(alongside ontology metadata) and validated via pyshacl against the data graph
reconstructed from FalkorDB by `LPGToRDFSerializer`.

Per RDF_LPG_MAPPING.md, reads never trigger reasoning; validation is on-demand.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiosqlite
from pyshacl import validate as shacl_validate  # type: ignore[import-untyped]
from rdflib import Graph

from app.core.exceptions import NotFoundError, ValidationFailed
from app.core.logging import get_logger
from app.ontology.service import OntologyService
from app.rdf_bridge.parser import parse_rdf_string

log = get_logger(__name__)


@dataclass
class ValidationReport:
    conforms: bool
    results_graph_ttl: str
    text: str
    # Structured per-violation list extracted from the report graph.
    violations: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "conforms": self.conforms,
            "text": self.text,
            "reportTurtle": self.results_graph_ttl,
            "violations": self.violations,
        }


class ShaclService:
    def __init__(
        self, sqlite_path: str | Path, ontology_service: OntologyService
    ) -> None:
        self._sqlite_path = str(sqlite_path)
        self._ontology = ontology_service

    async def init_db(self) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS shacl_shapes (
                    ontology_slug TEXT PRIMARY KEY,
                    body_ttl      TEXT NOT NULL,
                    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            await db.commit()

    # -------- shape CRUD (single TTL doc per ontology) --------

    async def set_shapes(self, slug: str, body_ttl: str) -> None:
        # Validate syntactically by parsing.
        try:
            parse_rdf_string(body_ttl, format="turtle")
        except Exception as exc:
            raise ValidationFailed(f"Invalid SHACL TTL: {exc}") from exc
        # Ensure the ontology exists.
        await self._ontology.get_by_slug(slug)
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute(
                "INSERT INTO shacl_shapes (ontology_slug, body_ttl) VALUES (?, ?) "
                "ON CONFLICT(ontology_slug) DO UPDATE SET body_ttl = excluded.body_ttl, "
                "updated_at = CURRENT_TIMESTAMP",
                (slug, body_ttl),
            )
            await db.commit()

    async def get_shapes(self, slug: str) -> str:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (
                await db.execute(
                    "SELECT body_ttl FROM shacl_shapes WHERE ontology_slug = ?", (slug,)
                )
            ).fetchone()
        if row is None:
            raise NotFoundError(f"No SHACL shapes configured for ontology {slug}")
        return row["body_ttl"]

    async def delete_shapes(self, slug: str) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute(
                "DELETE FROM shacl_shapes WHERE ontology_slug = ?", (slug,)
            )
            await db.commit()

    # -------- validation --------

    async def validate(
        self, slug: str, *, shapes_ttl: str | None = None
    ) -> ValidationReport:
        """Validate the ontology's data graph against its shapes.

        If `shapes_ttl` is provided, validate against that ad-hoc shape set;
        otherwise load the persisted shapes for the ontology. This supports
        the UI "try before saving" flow.
        """
        if shapes_ttl is None:
            shapes_ttl = await self.get_shapes(slug)

        shapes_graph = parse_rdf_string(shapes_ttl, format="turtle")
        # Rebuild the data graph from FalkorDB. This is exactly the same path
        # the export endpoint takes.
        data_bytes = await self._ontology.export_rdf(slug, format="turtle")
        data_graph = parse_rdf_string(data_bytes.decode("utf-8"), format="turtle")

        conforms, results_graph, results_text = shacl_validate(
            data_graph=data_graph,
            shacl_graph=shapes_graph,
            inference="rdfs",
            advanced=True,
            debug=False,
        )
        # results_graph is a Graph
        assert isinstance(results_graph, Graph)
        violations = _extract_violations(results_graph)
        return ValidationReport(
            conforms=bool(conforms),
            results_graph_ttl=results_graph.serialize(format="turtle"),
            text=str(results_text),
            violations=violations,
        )


# ---------- helpers ----------


def _extract_violations(report: Graph) -> list[dict[str, Any]]:
    """Pull structured fields out of a SHACL ValidationReport graph."""
    from rdflib import RDF, URIRef
    from rdflib.namespace import Namespace

    SH = Namespace("http://www.w3.org/ns/shacl#")
    out: list[dict[str, Any]] = []
    for result in report.subjects(RDF.type, SH.ValidationResult):
        entry: dict[str, Any] = {}
        for pred, key in (
            (SH.focusNode, "focusNode"),
            (SH.resultPath, "resultPath"),
            (SH.resultSeverity, "severity"),
            (SH.sourceConstraintComponent, "constraint"),
            (SH.sourceShape, "sourceShape"),
            (SH.value, "value"),
            (SH.resultMessage, "message"),
        ):
            obj = next(report.objects(result, pred), None)
            if obj is None:
                continue
            entry[key] = str(obj)
        out.append(entry)
    return out
