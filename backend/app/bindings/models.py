"""Dataclasses + enums for class bindings + ingest runs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class BindingMode(str, Enum):
    """How rows from a physical source live as ontology individuals.

    - materialize: cron or on-demand. Rows are pulled and synthesised
      as :Individual nodes with iri = <datasource slug>:<pk>. Good for
      reference data.
    - virtual: no copy. At query time the nl2query agent translates
      the class filter into SQL against the source and hydrates
      transient :Individual nodes into the response. Good for huge or
      fast-changing operational tables.
    - hybrid: materialise only {iri, label, embedding} so semantic
      search works; fetch full rows virtually on demand.
    """

    MATERIALIZE = "materialize"
    VIRTUAL = "virtual"
    HYBRID = "hybrid"


class IngestStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    OK = "ok"
    FAILED = "failed"
    SCHEMA_DRIFT = "schema_drift"


@dataclass
class PredicateSpec:
    """One predicate → column mapping within a binding.

    `datatype` is an xsd:* IRI for literal-valued properties; leave None
    for object-valued predicates (then the column carries a foreign key
    we reference by `iri_template`).
    """

    predicate: str
    column: str
    datatype: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "predicate": self.predicate,
            "column": self.column,
            "datatype": self.datatype,
        }


@dataclass
class Binding:
    """A single class-to-table binding.

    `predicate_json` is stored as JSON in SQLite; we don't try to be
    R2RML-clever. One binding per (project, class, datasource, table).
    Many bindings per class are legal (e.g. split customers across two
    warehouses).
    """

    id: int
    project_id: int
    ontology_slug: str
    class_iri: str
    datasource_id: int
    mode: BindingMode
    table: str
    pk_column: str
    label_column: str | None
    iri_template: str
    predicates: list[PredicateSpec] = field(default_factory=list)
    refresh_cron: str | None = None
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "projectId": self.project_id,
            "ontologySlug": self.ontology_slug,
            "classIri": self.class_iri,
            "datasourceId": self.datasource_id,
            "mode": self.mode.value,
            "table": self.table,
            "pkColumn": self.pk_column,
            "labelColumn": self.label_column,
            "iriTemplate": self.iri_template,
            "predicates": [p.to_dict() for p in self.predicates],
            "refreshCron": self.refresh_cron,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


@dataclass
class IngestRun:
    """Audit record for one materialise / hybrid-materialise pass."""

    id: int
    binding_id: int
    started_at: str
    finished_at: str | None
    rows_seen: int
    rows_upserted: int
    status: IngestStatus
    error: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "bindingId": self.binding_id,
            "startedAt": self.started_at,
            "finishedAt": self.finished_at,
            "rowsSeen": self.rows_seen,
            "rowsUpserted": self.rows_upserted,
            "status": self.status.value,
            "error": self.error,
        }
