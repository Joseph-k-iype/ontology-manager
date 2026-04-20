"""csv_to_ontology — proposes an ontology class + binding from a CSV sample.

The agent is deliberately narrow:

    START
      → build_prompt        (summarises headers + first ~50 rows)
      → call_llm            (returns a JSON proposal)
      → parse_and_validate  (coerces into a typed proposal; invalid → error)
    END

The proposal is a *draft*. The `/setup` wizard shows it for review; only
on explicit user accept does the platform materialise an ontology class
and a binding. The LLM cannot create anything by itself.

Uses the `authoring` agent slot by default; can be overridden via
`LLM__AGENTS__CSV_TO_ONTOLOGY__MODEL=...` when operators want a
different model for bulk imports.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.connectors.csv_connector import CSVConnector

if TYPE_CHECKING:
    from app.config import AppConfig
    from app.llm.client import LLMClient

try:
    from app.core.logging import get_logger
except ImportError:  # pragma: no cover - fallback for unit-test env
    def get_logger(name: str) -> logging.Logger:
        return logging.getLogger(name)

log = get_logger(__name__)


# Which agent config slot to pull from. Configured separately if present;
# otherwise falls back to the `authoring` slot so operators don't need to
# edit `config.yaml` to get a working default.
_AGENT_KEY = "csv_to_ontology"
_AGENT_FALLBACK = "authoring"


@dataclass
class PredicateProposal:
    predicate_local: str  # e.g. "hasDOB"
    column: str
    datatype: str | None
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "predicateLocal": self.predicate_local,
            "column": self.column,
            "datatype": self.datatype,
            "description": self.description,
        }


@dataclass
class CSVProposal:
    class_local: str
    class_label: str
    class_definition: str
    iri_template: str
    pk_column: str
    label_column: str | None
    predicates: list[PredicateProposal] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "classLocal": self.class_local,
            "classLabel": self.class_label,
            "classDefinition": self.class_definition,
            "iriTemplate": self.iri_template,
            "pkColumn": self.pk_column,
            "labelColumn": self.label_column,
            "predicates": [p.to_dict() for p in self.predicates],
            "error": self.error,
        }


class CSVToOntologyAgent:
    """LLM-drafted class + binding proposal for a single CSV file."""

    def __init__(self, *, config: "AppConfig", llm: "LLMClient") -> None:
        self._config = config
        self._llm = llm

    def _agent_slot(self) -> str:
        return _AGENT_KEY if _AGENT_KEY in self._config.llm.agents else _AGENT_FALLBACK

    async def propose(
        self,
        *,
        csv_path: str,
        namespace: str,
        sample_rows: int = 50,
    ) -> CSVProposal:
        """Read the CSV, summarise, ask the LLM, parse, return the proposal."""

        connector = CSVConnector(csv_path)
        schemas = await connector.introspect()
        if not schemas:
            return CSVProposal(
                class_local="",
                class_label="",
                class_definition="",
                iri_template="",
                pk_column="",
                label_column=None,
                error="empty CSV: no headers detected",
            )
        schema = schemas[0]
        rows_page, _ = await connector.fetch_page(
            table=schema.table, cursor=0, limit=sample_rows
        )

        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _format_user_prompt(
                    namespace=namespace,
                    file_name=csv_path.rsplit("/", 1)[-1],
                    columns=[c.to_dict() for c in schema.columns],
                    row_count=schema.row_count,
                    sample=rows_page[:10],
                ),
            },
        ]
        try:
            result = await self._llm.chat(
                self._agent_slot(), messages, temperature=0.2
            )
        except Exception as exc:  # pragma: no cover - surfaced to caller
            log.warning("csv_to_ontology.llm_failed %s", exc)
            return _fallback_proposal(
                schema=schema, namespace=namespace, error=str(exc)
            )

        proposal = _parse_json(result.content, schema=schema, namespace=namespace)
        return proposal


# ---------- prompt + parser ----------


_SYSTEM_PROMPT = (
    "You are an ontology architect helping a user lift a CSV into an OWL class. "
    "Return STRICT JSON (no markdown) with keys: "
    "class_local, class_label, class_definition, iri_template, pk_column, "
    "label_column, predicates. "
    "`class_local` is a PascalCase identifier derived from the filename. "
    "`class_definition` is one concise sentence describing what each row is. "
    "`iri_template` MUST contain {pk_column}. Example: 'ds:customers/{customer_id}'. "
    "`predicates` is a list of {predicate_local, column, datatype, description}. "
    "`datatype` is an xsd:* IRI like 'http://www.w3.org/2001/XMLSchema#integer'. "
    "Pick `label_column` from a text column that best names a row (null if none). "
    "Do not invent columns; use only what the user gave you."
)


def _format_user_prompt(
    *,
    namespace: str,
    file_name: str,
    columns: list[dict[str, Any]],
    row_count: int,
    sample: list[dict[str, Any]],
) -> str:
    col_lines = [
        f"- {c['name']} ({c.get('xsdDatatype') or c.get('sqlType')})"
        for c in columns
    ]
    sample_lines = [json.dumps(r, default=str) for r in sample]
    return (
        f"Namespace: {namespace}\n"
        f"File: {file_name}\n"
        f"Rows (approx): {row_count}\n\n"
        f"Columns:\n" + "\n".join(col_lines) + "\n\n"
        f"Sample rows:\n" + "\n".join(sample_lines)
    )


_SAFE = re.compile(r"[^A-Za-z0-9]")


def _pascal_case(name: str) -> str:
    parts = [p for p in _SAFE.split(name) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or "Entity"


def _parse_json(content: str, *, schema: Any, namespace: str) -> CSVProposal:
    """Parse the LLM's JSON; fall back to a safe default if it's garbage."""

    # Strip trivial markdown fences if the model still emitted them.
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return _fallback_proposal(
            schema=schema, namespace=namespace, error=f"LLM JSON parse: {exc}"
        )

    try:
        column_names = {c.name for c in schema.columns}
        predicates = []
        for p in data.get("predicates", []):
            col = p.get("column")
            if col not in column_names:
                continue
            predicates.append(
                PredicateProposal(
                    predicate_local=str(p.get("predicate_local") or p.get("predicateLocal") or ""),
                    column=str(col),
                    datatype=p.get("datatype"),
                    description=str(p.get("description", "")),
                )
            )
        pk_column = str(data.get("pk_column") or data.get("pkColumn") or "")
        if pk_column not in column_names:
            pk_column = next(iter(column_names), "")
        label_column = data.get("label_column") or data.get("labelColumn")
        if label_column and label_column not in column_names:
            label_column = None
        class_local = _pascal_case(
            str(data.get("class_local") or data.get("classLocal") or schema.table)
        )
        iri_template = str(data.get("iri_template") or data.get("iriTemplate") or "")
        if "{" not in iri_template or "}" not in iri_template:
            iri_template = f"ds:{schema.table}/{{{pk_column}}}"
        return CSVProposal(
            class_local=class_local,
            class_label=str(data.get("class_label") or data.get("classLabel") or class_local),
            class_definition=str(
                data.get("class_definition")
                or data.get("classDefinition")
                or f"A row in {schema.table}"
            ),
            iri_template=iri_template,
            pk_column=pk_column,
            label_column=label_column,
            predicates=predicates,
        )
    except Exception as exc:  # pragma: no cover - defensive
        return _fallback_proposal(
            schema=schema, namespace=namespace, error=f"proposal parse: {exc}"
        )


def _fallback_proposal(
    *, schema: Any, namespace: str, error: str | None = None
) -> CSVProposal:
    """Heuristic proposal — used when the LLM is unavailable or returns junk."""

    class_local = _pascal_case(schema.table)
    pk_col = next(
        (c.name for c in schema.columns if c.primary_key),
        schema.columns[0].name if schema.columns else "id",
    )
    # Pick a label column: first non-pk text column.
    label_col = None
    for c in schema.columns:
        if c.name == pk_col:
            continue
        if c.xsd_datatype and "string" in c.xsd_datatype:
            label_col = c.name
            break
    predicates = [
        PredicateProposal(
            predicate_local=f"has{_pascal_case(c.name)}",
            column=c.name,
            datatype=c.xsd_datatype,
            description=f"Value of {c.name} on the row.",
        )
        for c in schema.columns
        if c.name != pk_col
    ]
    return CSVProposal(
        class_local=class_local,
        class_label=class_local,
        class_definition=f"A row in {schema.table}",
        iri_template=f"{namespace}:{schema.table}/{{{pk_col}}}",
        pk_column=pk_col,
        label_column=label_col,
        predicates=predicates,
        error=error,
    )
