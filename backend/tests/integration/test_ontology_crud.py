"""Phase 3 — Class / Property / Individual CRUD integration tests.

Each test runs against the real FalkorDB via `falkor_client` and drives the
`OntologyService` directly (skipping HTTP) so failures point at logic, not
wiring. HTTP-route coverage is handled by a separate httpx-based smoke test.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

from app.core.exceptions import ConflictError, NotFoundError, ValidationFailed
from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService


@pytest_asyncio.fixture
async def service(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        svc = OntologyService(falkor_client, Path(tmp) / "ontology.sqlite")
        await svc.init_db()
        yield svc


@pytest.mark.asyncio
async def test_class_crud_full_cycle(service: OntologyService, falkor_client: FalkorClient) -> None:
    await falkor_client.drop_graph("onto:crud-class")
    await service.create(slug="crud-class", role="spoke")

    # Create
    created = await service.upsert_class(
        "crud-class",
        iri="https://example.com/ns/Customer",
        labels=[{"value": "Customer", "lang": "en"}],
        definitions=[{"value": "A buyer.", "lang": "en"}],
    )
    assert created["iri"] == "https://example.com/ns/Customer"
    assert created["label"] == "Customer"
    assert created["definitions"][0]["value"] == "A buyer."

    # Update (add parent class) — parent should be auto-created as shell.
    updated = await service.upsert_class(
        "crud-class",
        iri="https://example.com/ns/Customer",
        labels=[{"value": "Customer", "lang": "en"}],
        parents=["https://example.com/ns/Person"],
    )
    assert "https://example.com/ns/Person" in updated["parents"]

    # Self-loop rejected
    with pytest.raises(ValidationFailed):
        await service.upsert_class(
            "crud-class",
            iri="https://example.com/ns/Customer",
            parents=["https://example.com/ns/Customer"],
        )

    # Cannot delete Person while Customer subclasses it.
    with pytest.raises(ConflictError):
        await service.delete_class("crud-class", "https://example.com/ns/Person")

    # Delete the subclass first, then the parent.
    await service.delete_class("crud-class", "https://example.com/ns/Customer")
    await service.delete_class("crud-class", "https://example.com/ns/Person")

    with pytest.raises(NotFoundError):
        await service.get_class("crud-class", "https://example.com/ns/Customer")


@pytest.mark.asyncio
async def test_individual_crud_with_literals(
    service: OntologyService, falkor_client: FalkorClient
) -> None:
    await falkor_client.drop_graph("onto:crud-ind")
    await service.create(slug="crud-ind", role="spoke")

    await service.upsert_class(
        "crud-ind",
        iri="https://example.com/ns/Customer",
        labels=[{"value": "Customer", "lang": "en"}],
    )

    created = await service.upsert_individual(
        "crud-ind",
        iri="https://example.com/ns/alice",
        classes=["https://example.com/ns/Customer"],
        labels=[{"value": "Alice", "lang": "en"}],
        literals=[
            {
                "property": "https://example.com/ns/email",
                "value": "alice@example.com",
                "datatype": "http://www.w3.org/2001/XMLSchema#string",
                "lang": None,
            }
        ],
    )
    assert created["label"] == "Alice"
    assert created["literals"][0]["value"] == "alice@example.com"

    # list by class
    listed = await service.list_individuals("crud-ind", klass="https://example.com/ns/Customer")
    assert any(i["iri"] == "https://example.com/ns/alice" for i in listed)

    # must declare at least one class
    with pytest.raises(ValidationFailed):
        await service.upsert_individual(
            "crud-ind", iri="https://example.com/ns/bob", classes=[]
        )

    await service.delete_individual("crud-ind", "https://example.com/ns/alice")
    with pytest.raises(NotFoundError):
        await service.get_individual("crud-ind", "https://example.com/ns/alice")


@pytest.mark.asyncio
async def test_property_crud(service: OntologyService, falkor_client: FalkorClient) -> None:
    await falkor_client.drop_graph("onto:crud-prop")
    await service.create(slug="crud-prop", role="spoke")

    await service.upsert_object_property(
        "crud-prop",
        iri="https://example.com/ns/knows",
        labels=[{"value": "knows", "lang": "en"}],
        domain=["https://example.com/ns/Person"],
        range_=["https://example.com/ns/Person"],
        symmetric=True,
    )
    await service.upsert_datatype_property(
        "crud-prop",
        iri="https://example.com/ns/age",
        labels=[{"value": "age", "lang": "en"}],
        domain=["https://example.com/ns/Person"],
        range_=["http://www.w3.org/2001/XMLSchema#integer"],
        functional=True,
    )

    # Verify presence via export
    rdf = await service.export_rdf("crud-prop", format="turtle")
    text = rdf.decode("utf-8")
    assert "knows" in text
    assert "age" in text
    assert "SymmetricProperty" in text
    assert "FunctionalProperty" in text

    await service.delete_object_property("crud-prop", "https://example.com/ns/knows")
    await service.delete_datatype_property("crud-prop", "https://example.com/ns/age")


@pytest.mark.asyncio
async def test_iri_validation(service: OntologyService, falkor_client: FalkorClient) -> None:
    await falkor_client.drop_graph("onto:crud-iri")
    await service.create(slug="crud-iri", role="spoke")

    with pytest.raises(ValidationFailed):
        await service.upsert_class("crud-iri", iri="not-an-iri")
    with pytest.raises(ValidationFailed):
        await service.upsert_class("crud-iri", iri="")
