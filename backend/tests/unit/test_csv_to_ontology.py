"""Unit tests for the csv_to_ontology agent.

No real LLM call — a `FakeLLM` returns canned JSON and the agent's
parser + validator is exercised. The heuristic fallback path is also
verified (so the feature still works offline).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agents.csv_to_ontology import (
    CSVProposal,
    CSVToOntologyAgent,
    _fallback_proposal,
    _pascal_case,
    _parse_json,
)


class FakeLLM:
    def __init__(self, reply: str | Exception) -> None:
        self._reply = reply

    async def chat(self, agent, messages, *, temperature=None, max_tokens=None):
        if isinstance(self._reply, Exception):
            raise self._reply

        class _R:
            content = self._reply  # type: ignore[assignment]
            model = "fake"
            prompt_tokens = None
            completion_tokens = None
            cached_tokens = None

        return _R()


class FakeConfig:
    class _llm:
        agents: dict = {"authoring": object()}

    llm = _llm()


@pytest.fixture
def customers_csv(tmp_path: Path) -> Path:
    p = tmp_path / "customers.csv"
    p.write_text(
        "customer_id,full_name,email,signup_year\n"
        "c-001,Alice,alice@acme.io,2020\n"
        "c-002,Bob,bob@acme.io,2021\n"
        "c-003,Carla,carla@acme.io,2022\n",
        encoding="utf-8",
    )
    return p


# ---------- _pascal_case ----------


def test_pascal_case_basic() -> None:
    assert _pascal_case("patient_data") == "PatientData"
    assert _pascal_case("customers") == "Customers"
    assert _pascal_case("customers-2024") == "Customers2024"
    assert _pascal_case("") == "Entity"


# ---------- parser ----------


class _DummySchema:
    def __init__(self, table, columns):
        self.table = table
        self.columns = columns


class _DummyCol:
    def __init__(self, name, xsd_datatype=None, primary_key=False):
        self.name = name
        self.xsd_datatype = xsd_datatype
        self.primary_key = primary_key


def test_parser_strips_markdown_and_validates_columns() -> None:
    schema = _DummySchema(
        "customers",
        [
            _DummyCol("customer_id", primary_key=True),
            _DummyCol("full_name", "http://www.w3.org/2001/XMLSchema#string"),
        ],
    )
    reply = "```json\n" + json.dumps(
        {
            "class_local": "Customer",
            "class_label": "Customer",
            "class_definition": "A paying customer.",
            "iri_template": "ds:customers/{customer_id}",
            "pk_column": "customer_id",
            "label_column": "full_name",
            "predicates": [
                {
                    "predicate_local": "hasFullName",
                    "column": "full_name",
                    "datatype": "http://www.w3.org/2001/XMLSchema#string",
                    "description": "Display name of the customer",
                },
                # Column the agent invented; must be dropped.
                {
                    "predicate_local": "hasPhantom",
                    "column": "phantom",
                    "datatype": "http://www.w3.org/2001/XMLSchema#string",
                    "description": "not present",
                },
            ],
        }
    ) + "\n```"
    proposal = _parse_json(reply, schema=schema, namespace="ds")
    assert proposal.class_local == "Customer"
    assert proposal.pk_column == "customer_id"
    assert proposal.label_column == "full_name"
    assert [p.column for p in proposal.predicates] == ["full_name"]


def test_parser_backfills_missing_iri_template() -> None:
    schema = _DummySchema("customers", [_DummyCol("customer_id", primary_key=True)])
    reply = json.dumps(
        {
            "class_local": "Customer",
            "pk_column": "customer_id",
            "iri_template": "no-placeholder",
        }
    )
    proposal = _parse_json(reply, schema=schema, namespace="ds")
    assert "{customer_id}" in proposal.iri_template


def test_parser_returns_error_on_invalid_json() -> None:
    schema = _DummySchema(
        "t",
        [_DummyCol("id", primary_key=True)],
    )
    proposal = _parse_json("not json at all", schema=schema, namespace="ds")
    assert proposal.error is not None
    assert "JSON parse" in proposal.error


# ---------- _fallback_proposal ----------


def test_fallback_proposal_works_without_llm() -> None:
    schema = _DummySchema(
        "customers",
        [
            _DummyCol("customer_id", primary_key=True),
            _DummyCol("full_name", "http://www.w3.org/2001/XMLSchema#string"),
            _DummyCol("signup_year", "http://www.w3.org/2001/XMLSchema#integer"),
        ],
    )
    p = _fallback_proposal(schema=schema, namespace="ds")
    assert p.class_local == "Customers"
    assert p.pk_column == "customer_id"
    assert p.label_column == "full_name"
    assert any(pr.column == "signup_year" for pr in p.predicates)
    assert all(pr.predicate_local.startswith("has") for pr in p.predicates)


# ---------- end-to-end agent ----------


@pytest.mark.asyncio
async def test_agent_propose_with_fake_llm(customers_csv: Path) -> None:
    reply = json.dumps(
        {
            "class_local": "Customer",
            "class_label": "Customer",
            "class_definition": "A paying customer.",
            "iri_template": "ds:customers/{customer_id}",
            "pk_column": "customer_id",
            "label_column": "full_name",
            "predicates": [
                {
                    "predicate_local": "hasEmail",
                    "column": "email",
                    "datatype": "http://www.w3.org/2001/XMLSchema#string",
                    "description": "Email address",
                }
            ],
        }
    )
    agent = CSVToOntologyAgent(config=FakeConfig(), llm=FakeLLM(reply))
    result = await agent.propose(
        csv_path=str(customers_csv), namespace="ds", sample_rows=3
    )
    assert isinstance(result, CSVProposal)
    assert result.class_local == "Customer"
    assert result.pk_column == "customer_id"
    assert any(p.column == "email" for p in result.predicates)


@pytest.mark.asyncio
async def test_agent_falls_back_when_llm_raises(customers_csv: Path) -> None:
    agent = CSVToOntologyAgent(
        config=FakeConfig(), llm=FakeLLM(RuntimeError("boom"))
    )
    result = await agent.propose(
        csv_path=str(customers_csv), namespace="ds", sample_rows=3
    )
    assert result.error == "boom"
    # Heuristic fallback still produced usable content.
    assert result.class_local == "Customers"
    assert result.pk_column == "customer_id"
    assert result.predicates  # non-empty
