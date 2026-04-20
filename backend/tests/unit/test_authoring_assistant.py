"""Unit tests for the authoring_assistant agent.

We drive a fake LLM that emits JSON; the sanitiser is the contract —
unknown-IRI changes get dropped with a warning, valid ones pass
through. Nothing touches the network.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from app.agents.authoring_assistant import AuthoringAssistantAgent


@dataclass
class _FakeClass:
    iri: str
    label: str
    parent: str | None = None
    definition: str = ""


@dataclass
class _FakeProperty:
    iri: str
    label: str
    kind: str
    domain: str | None = None
    range: str | None = None


class _FakeOntology:
    def __init__(
        self,
        classes: list[_FakeClass],
        properties: list[_FakeProperty] | None = None,
    ) -> None:
        self._classes = classes
        self._properties = properties or []

    async def list_classes(self, slug: str) -> list[_FakeClass]:
        return list(self._classes)

    async def list_properties(self, slug: str) -> list[_FakeProperty]:
        return list(self._properties)


class _FakeLLM:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[tuple] = []

    async def chat(self, slot: str, messages: list[dict], **kwargs):
        self.calls.append((slot, messages, kwargs))
        return SimpleNamespace(content=self.content)


def _config() -> SimpleNamespace:
    # Mirror the shape AppConfig.llm.agents exposes (mapping-like).
    return SimpleNamespace(llm=SimpleNamespace(agents={"authoring": object()}))


@pytest.mark.asyncio
async def test_proposes_valid_subclass() -> None:
    content = json.dumps(
        {
            "title": "Add :HighRiskPatient",
            "summary": "High-risk subclass anchored under Patient.",
            "changes": [
                {
                    "op": "addClass",
                    "target": {
                        "newIri": "ex:HighRiskPatient",
                        "label": "High-risk patient",
                        "definition": "A patient flagged as high risk.",
                        "parentIri": "ex:Patient",
                    },
                },
            ],
        }
    )
    agent = AuthoringAssistantAgent(
        config=_config(),
        llm=_FakeLLM(content),
        ontology=_FakeOntology([_FakeClass(iri="ex:Patient", label="Patient")]),
    )
    proposal = await agent.propose(
        ontology_slug="clinical",
        intent="Add a high-risk-patient subclass of :Patient.",
    )
    assert proposal.error is None
    assert len(proposal.changes) == 1
    assert proposal.changes[0].op == "addClass"
    assert proposal.changes[0].target["parentIri"] == "ex:Patient"


@pytest.mark.asyncio
async def test_drops_unknown_iri_with_warning() -> None:
    content = json.dumps(
        {
            "title": "Add something",
            "summary": "",
            "changes": [
                {
                    "op": "addSubclass",
                    "target": {
                        "childIri": "ex:MadeUp",
                        "parentIri": "ex:AlsoMadeUp",
                    },
                },
                {
                    "op": "addClass",
                    "target": {
                        "newIri": "ex:ValidNew",
                        "parentIri": "ex:Hallucinated",
                    },
                },
            ],
        }
    )
    agent = AuthoringAssistantAgent(
        config=_config(),
        llm=_FakeLLM(content),
        ontology=_FakeOntology([_FakeClass(iri="ex:Patient", label="Patient")]),
    )
    proposal = await agent.propose(
        ontology_slug="clinical", intent="garbage"
    )
    # addSubclass is dropped (unknown on both sides); addClass survives with
    # the parent re-anchored to None.
    ops = [c.op for c in proposal.changes]
    assert ops == ["addClass"]
    assert proposal.changes[0].target["parentIri"] is None
    assert len(proposal.warnings) >= 2


@pytest.mark.asyncio
async def test_errors_on_invalid_json() -> None:
    agent = AuthoringAssistantAgent(
        config=_config(),
        llm=_FakeLLM("not JSON"),
        ontology=_FakeOntology([_FakeClass(iri="ex:Patient", label="Patient")]),
    )
    proposal = await agent.propose(
        ontology_slug="clinical", intent="anything"
    )
    assert proposal.error is not None
    assert proposal.changes == []


@pytest.mark.asyncio
async def test_restriction_requires_known_property() -> None:
    content = json.dumps(
        {
            "title": "Constrain Patient",
            "summary": "",
            "changes": [
                {
                    "op": "addRestriction",
                    "target": {
                        "classIri": "ex:Patient",
                        "onPropertyIri": "ex:hasDOB",
                        "kind": "exactly",
                        "count": 1,
                    },
                },
                {
                    "op": "addRestriction",
                    "target": {
                        "classIri": "ex:Patient",
                        "onPropertyIri": "ex:ghost",
                        "kind": "some",
                    },
                },
            ],
        }
    )
    agent = AuthoringAssistantAgent(
        config=_config(),
        llm=_FakeLLM(content),
        ontology=_FakeOntology(
            [_FakeClass(iri="ex:Patient", label="Patient")],
            [_FakeProperty(iri="ex:hasDOB", label="hasDOB", kind="datatype")],
        ),
    )
    proposal = await agent.propose(
        ontology_slug="clinical", intent="add cardinality"
    )
    assert [c.op for c in proposal.changes] == ["addRestriction"]
    assert proposal.changes[0].target["onPropertyIri"] == "ex:hasDOB"
    assert any("ex:ghost" in w for w in proposal.warnings)


@pytest.mark.asyncio
async def test_empty_ontology_short_circuits() -> None:
    agent = AuthoringAssistantAgent(
        config=_config(),
        llm=_FakeLLM("should not be called"),
        ontology=_FakeOntology([]),
    )
    proposal = await agent.propose(
        ontology_slug="empty", intent="Add a class."
    )
    assert proposal.error == "empty ontology"
    assert proposal.changes == []
