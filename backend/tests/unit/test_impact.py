"""Unit tests for `ImpactService.analyze`.

FalkorClient is stubbed with canned rows per cypher fragment so we
can pin that subclasses / individuals / properties / bindings /
alignments all roll up into a coherent report.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.bindings.models import BindingMode, PredicateSpec
from app.bindings.repo import BindingRepo
from app.impact.service import ImpactService


class _FakeFalkor:
    def __init__(self, canned: dict[str, list[dict]]) -> None:
        # Map from "graph:cypher-fragment" → rows.
        self._canned = canned

    async def query(self, graph: str, cypher: str, params: dict) -> list[dict]:
        for key, rows in self._canned.items():
            g, frag = key.split("|", 1)
            if g == graph and frag in cypher:
                return rows
        return []


@pytest.mark.asyncio
async def test_analyze_rolls_everything_up(tmp_path: Path) -> None:
    # Bindings repo with one binding on the class.
    br = BindingRepo(tmp_path / "s.db")
    await br.init_schema()
    await br.create_binding(
        project_id=1,
        ontology_slug="clinical",
        class_iri="ex:Patient",
        datasource_id=1,
        mode=BindingMode.HYBRID,
        table="public.patients",
        pk_column="id",
        label_column=None,
        iri_template="ds:p/{id}",
        predicates=[],
        refresh_cron=None,
    )

    falkor = _FakeFalkor(
        {
            "onto:clinical|MATCH (c:Class)-[:SUBCLASS_OF*1..]->(parent:Class {iri: $iri})\n            RETURN DISTINCT":
                [{"iri": "ex:HighRiskPatient", "label": "High-risk patient"}],
            "onto:clinical|MATCH (c:Class)-[:SUBCLASS_OF*1..]->(parent:Class {iri: $iri})\n            RETURN count":
                [{"n": 1}],
            "onto:clinical|MATCH (i:Individual)-[:INSTANCE_OF]->(c:Class {iri: $iri})\n            RETURN i.iri":
                [{"iri": "ex:p-1", "label": "Alice"}],
            "onto:clinical|MATCH (i:Individual)-[:INSTANCE_OF]->(c:Class {iri: $iri})\n            RETURN count":
                [{"n": 42}],
            "onto:clinical|MATCH (p)-[r:DOMAIN|RANGE]->(c:Class {iri: $iri})":
                [
                    {
                        "iri": "ex:hasEncounter",
                        "label": "hasEncounter",
                        "relkind": "DOMAIN",
                        "kinds": ["ObjectProperty"],
                    },
                    {
                        "iri": "ex:hasDOB",
                        "label": "hasDOB",
                        "relkind": "DOMAIN",
                        "kinds": ["DatatypeProperty"],
                    },
                ],
            "alignment|MATCH (a)-[r]->(b)\n            WHERE a.iri = $iri OR b.iri = $iri\n            RETURN a.iri":
                [
                    {
                        "source": "ex:Patient",
                        "target": "gist:Person",
                        "kind": "ALIGNED",
                        "status": "accepted",
                    }
                ],
            "alignment|MATCH (a)-[r]->(b)\n            WHERE a.iri = $iri OR b.iri = $iri\n            RETURN count":
                [{"n": 1}],
        }
    )

    svc = ImpactService(falkor=falkor, binding_repo=br)
    report = await svc.analyze(ontology_slug="clinical", class_iri="ex:Patient")

    assert report.class_iri == "ex:Patient"
    assert report.counts["subclasses"] == 1
    assert report.counts["individuals"] == 42
    assert report.counts["objectProperties"] == 1
    assert report.counts["datatypeProperties"] == 1
    assert report.counts["bindings"] == 1
    assert report.counts["alignments"] == 1

    kinds = {d.kind for d in report.deps}
    assert {"subclass", "individual", "object_property", "datatype_property", "binding", "alignment"}.issubset(
        kinds
    )

    # The alignment dep reports the *other* side, not the class itself.
    align = next(d for d in report.deps if d.kind == "alignment")
    assert align.iri == "gist:Person"


@pytest.mark.asyncio
async def test_analyze_tolerates_missing_graph() -> None:
    class _FlakyFalkor:
        async def query(self, *a, **k):
            raise RuntimeError("graph missing")

    svc = ImpactService(falkor=_FlakyFalkor())
    report = await svc.analyze(ontology_slug="nope", class_iri="ex:Thing")
    assert report.counts.get("subclasses", 0) == 0
    assert report.counts.get("individuals", 0) == 0
    # All probes logged warnings, none crashed.
    assert report.warnings


@pytest.mark.asyncio
async def test_analyze_handles_no_bindings_repo() -> None:
    svc = ImpactService(falkor=_FakeFalkor({}), binding_repo=None)
    report = await svc.analyze(ontology_slug="x", class_iri="ex:Y")
    assert report.counts["bindings"] == 0
