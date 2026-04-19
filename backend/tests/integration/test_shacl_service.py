"""Phase 3 — SHACL shape store + pyshacl validation integration tests.

Creates a tiny ontology via CRUD, adds a shape that requires all Customers to
have exactly one email, and validates: first with a conforming data set, then
with a violating one.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

from app.core.exceptions import NotFoundError
from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService
from app.shacl.service import ShaclService


@pytest_asyncio.fixture
async def services(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "t.sqlite"
        onto = OntologyService(falkor_client, db)
        await onto.init_db()
        shacl = ShaclService(db, onto)
        await shacl.init_db()
        yield onto, shacl


SHAPES_TTL = """
@prefix sh:   <http://www.w3.org/ns/shacl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix ex:   <https://example.com/ns/> .

ex:CustomerShape
    a sh:NodeShape ;
    sh:targetClass ex:Customer ;
    sh:property [
        sh:path ex:hasEmail ;
        sh:datatype xsd:string ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:pattern "^[^@]+@[^@]+\\\\.[^@]+$" ;
        sh:message "Customer must have exactly one well-formed email"
    ] .
"""


async def _build_ontology(onto: OntologyService, slug: str) -> None:
    await onto.create(slug=slug, role="spoke")
    await onto.upsert_class(
        slug,
        iri="https://example.com/ns/Customer",
        labels=[{"value": "Customer", "lang": "en"}],
    )
    await onto.upsert_datatype_property(
        slug,
        iri="https://example.com/ns/hasEmail",
        labels=[{"value": "has email", "lang": "en"}],
        domain=["https://example.com/ns/Customer"],
        range_=["http://www.w3.org/2001/XMLSchema#string"],
    )


@pytest.mark.asyncio
async def test_shapes_crud_roundtrip(services, falkor_client: FalkorClient) -> None:
    onto, shacl = services
    await falkor_client.drop_graph("onto:shacl-crud")
    await _build_ontology(onto, "shacl-crud")

    with pytest.raises(NotFoundError):
        await shacl.get_shapes("shacl-crud")

    await shacl.set_shapes("shacl-crud", SHAPES_TTL)
    assert "CustomerShape" in await shacl.get_shapes("shacl-crud")

    # Replace works (no conflict).
    await shacl.set_shapes("shacl-crud", SHAPES_TTL)

    await shacl.delete_shapes("shacl-crud")
    with pytest.raises(NotFoundError):
        await shacl.get_shapes("shacl-crud")


@pytest.mark.asyncio
async def test_validation_detects_violations(services, falkor_client: FalkorClient) -> None:
    onto, shacl = services
    await falkor_client.drop_graph("onto:shacl-val")
    await _build_ontology(onto, "shacl-val")
    await shacl.set_shapes("shacl-val", SHAPES_TTL)

    # Conforming individual.
    await onto.upsert_individual(
        "shacl-val",
        iri="https://example.com/ns/alice",
        classes=["https://example.com/ns/Customer"],
        labels=[{"value": "Alice", "lang": "en"}],
        literals=[
            {
                "property": "https://example.com/ns/hasEmail",
                "value": "alice@example.com",
                "datatype": "http://www.w3.org/2001/XMLSchema#string",
                "lang": None,
            }
        ],
    )
    report = await shacl.validate("shacl-val")
    assert report.conforms is True, report.text

    # Violating individual: missing email.
    await onto.upsert_individual(
        "shacl-val",
        iri="https://example.com/ns/bob",
        classes=["https://example.com/ns/Customer"],
        labels=[{"value": "Bob", "lang": "en"}],
        literals=[],
    )
    report = await shacl.validate("shacl-val")
    assert report.conforms is False
    assert any(
        "https://example.com/ns/bob" == v.get("focusNode") for v in report.violations
    ), report.violations


@pytest.mark.asyncio
async def test_ad_hoc_shape_override_does_not_persist(
    services, falkor_client: FalkorClient
) -> None:
    onto, shacl = services
    await falkor_client.drop_graph("onto:shacl-adhoc")
    await _build_ontology(onto, "shacl-adhoc")

    # No saved shapes → validating without an override must raise NotFound.
    with pytest.raises(NotFoundError):
        await shacl.validate("shacl-adhoc")

    # Ad-hoc override works without persisting.
    report = await shacl.validate("shacl-adhoc", shapes_ttl=SHAPES_TTL)
    assert report.conforms is True
    with pytest.raises(NotFoundError):
        await shacl.get_shapes("shacl-adhoc")
