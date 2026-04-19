"""Phase 4 — OWL-RL materialization integration tests."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService
from app.reasoner import Materializer


@pytest_asyncio.fixture
async def services(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.sqlite"
        onto = OntologyService(falkor_client, db)
        await onto.init_db()
        materializer = Materializer(falkor=falkor_client, ontology=onto)
        yield onto, materializer


async def _count_inferred_subclass(
    falkor_client: FalkorClient, graph_key: str
) -> int:
    rows = await falkor_client.query(
        graph_key,
        "MATCH ()-[r:SUBCLASS_OF]->() WHERE r.inferred = true RETURN count(r) AS n",
    )
    return int(rows[0].get("n", 0)) if rows else 0


async def _count_asserted_subclass(
    falkor_client: FalkorClient, graph_key: str
) -> int:
    rows = await falkor_client.query(
        graph_key,
        "MATCH ()-[r:SUBCLASS_OF]->() WHERE coalesce(r.inferred, false) = false "
        "RETURN count(r) AS n",
    )
    return int(rows[0].get("n", 0)) if rows else 0


@pytest.mark.asyncio
async def test_transitive_subclass_materialized(
    services, falkor_client: FalkorClient
) -> None:
    onto, materializer = services
    slug = "reason-subclass"
    graph_key = f"onto:{slug}"
    await falkor_client.drop_graph(graph_key)
    await onto.create(slug=slug, role="spoke")

    # A ← B ← C (chain of direct subClassOf)
    for iri in ("https://ex/A", "https://ex/B", "https://ex/C"):
        await onto.upsert_class(
            slug,
            iri=iri,
            labels=[{"value": iri.rsplit("/", 1)[-1], "lang": "en"}],
        )
    await onto.upsert_class(
        slug, iri="https://ex/B", parents=["https://ex/A"]
    )
    await onto.upsert_class(
        slug, iri="https://ex/C", parents=["https://ex/B"]
    )

    asserted_before = await _count_asserted_subclass(falkor_client, graph_key)
    assert asserted_before == 2, "two direct subClassOf edges before reasoning"

    report = await materializer.materialize(slug)
    assert report.wrote_subclass_edges >= 1, report

    inferred = await _count_inferred_subclass(falkor_client, graph_key)
    # Must include C → A (transitive). RDFS reflexivity is filtered in the
    # materializer (s == o check), so we expect only the 1 transitive edge
    # plus possibly any class→class axiomatic, which we also drop.
    assert inferred >= 1

    # Direct (C → B → A) must still be asserted.
    rows = await falkor_client.query(
        graph_key,
        "MATCH (c:Class {iri: 'https://ex/C'})-[r:SUBCLASS_OF]->(a:Class {iri: 'https://ex/A'}) "
        "RETURN r.inferred AS inferred",
    )
    assert rows and rows[0]["inferred"] is True


@pytest.mark.asyncio
async def test_reasoner_is_idempotent(services, falkor_client: FalkorClient) -> None:
    onto, materializer = services
    slug = "reason-idem"
    graph_key = f"onto:{slug}"
    await falkor_client.drop_graph(graph_key)
    await onto.create(slug=slug, role="spoke")
    for iri in ("https://ex/X", "https://ex/Y", "https://ex/Z"):
        await onto.upsert_class(slug, iri=iri)
    await onto.upsert_class(slug, iri="https://ex/Y", parents=["https://ex/X"])
    await onto.upsert_class(slug, iri="https://ex/Z", parents=["https://ex/Y"])

    r1 = await materializer.materialize(slug)
    inferred1 = await _count_inferred_subclass(falkor_client, graph_key)
    r2 = await materializer.materialize(slug)
    inferred2 = await _count_inferred_subclass(falkor_client, graph_key)

    assert inferred1 == inferred2, (r1, r2, inferred1, inferred2)


@pytest.mark.asyncio
async def test_instance_of_via_subclass(services, falkor_client: FalkorClient) -> None:
    onto, materializer = services
    slug = "reason-instance"
    graph_key = f"onto:{slug}"
    await falkor_client.drop_graph(graph_key)
    await onto.create(slug=slug, role="spoke")
    await onto.upsert_class(slug, iri="https://ex/Animal")
    await onto.upsert_class(slug, iri="https://ex/Dog", parents=["https://ex/Animal"])
    await onto.upsert_individual(
        slug,
        iri="https://ex/rex",
        classes=["https://ex/Dog"],
        labels=[{"value": "Rex", "lang": "en"}],
    )

    report = await materializer.materialize(slug)
    assert report.wrote_instance_edges >= 1, report

    rows = await falkor_client.query(
        graph_key,
        "MATCH (i:Individual {iri: 'https://ex/rex'})-[r:INSTANCE_OF]->"
        "(c:Class {iri: 'https://ex/Animal'}) RETURN r.inferred AS inferred",
    )
    assert rows and rows[0]["inferred"] is True


@pytest.mark.asyncio
async def test_serializer_ignores_inferred_after_reason(
    services, falkor_client: FalkorClient
) -> None:
    """Round-trip export must not leak `inferred` edges."""
    onto, materializer = services
    slug = "reason-roundtrip"
    graph_key = f"onto:{slug}"
    await falkor_client.drop_graph(graph_key)
    await onto.create(slug=slug, role="spoke")
    await onto.upsert_class(slug, iri="https://ex/A")
    await onto.upsert_class(slug, iri="https://ex/B", parents=["https://ex/A"])
    await onto.upsert_class(slug, iri="https://ex/C", parents=["https://ex/B"])

    await materializer.materialize(slug)

    ttl = await onto.export_rdf(slug, format="turtle")
    text = ttl.decode("utf-8")

    # After materialization, transitive C→A is present as an inferred edge.
    # The serializer must hide it — the exported TTL should still describe
    # only the direct chain. A quick heuristic: count subClassOf triples.
    from rdflib import Graph

    g = Graph()
    g.parse(data=text, format="turtle")
    from rdflib.namespace import RDFS, URIRef

    subclass_triples = list(g.triples((None, RDFS.subClassOf, None)))
    # Only direct parents (B→A, C→B) should appear; C→A must be filtered out.
    assert len(subclass_triples) == 2, subclass_triples
    parents_of_c = {
        str(o)
        for s, _, o in subclass_triples
        if s == URIRef("https://ex/C")
    }
    assert parents_of_c == {"https://ex/B"}
