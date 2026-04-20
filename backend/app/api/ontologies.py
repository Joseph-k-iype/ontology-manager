from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.auth.rbac import Role, require_role
from app.core.exceptions import DomainError
from app.ontology.service import OntologyService

# Upload cap for RDF import: 50 MiB. Anything bigger either isn't a hand-authored
# spoke or should be streamed through a different path.
_MAX_IMPORT_BYTES = 50 * 1024 * 1024
_ALLOWED_RDF_FORMATS = {"turtle", "ttl", "xml", "rdf/xml", "json-ld", "jsonld", "nt", "n3"}


class LiteralRecord(BaseModel):
    value: str
    datatype: str | None = None
    lang: str | None = None


class PropertyLiteral(BaseModel):
    property: str
    value: str
    datatype: str | None = None
    lang: str | None = None


class ClassPayload(BaseModel):
    iri: str
    label: str | None = None
    labels: list[LiteralRecord] = Field(default_factory=list)
    comments: list[LiteralRecord] = Field(default_factory=list)
    definitions: list[LiteralRecord] = Field(default_factory=list)
    prefLabels: list[LiteralRecord] = Field(default_factory=list)
    altLabels: list[LiteralRecord] = Field(default_factory=list)
    parents: list[str] = Field(default_factory=list)
    deprecated: bool = False


class ObjectPropertyPayload(BaseModel):
    iri: str
    label: str | None = None
    labels: list[LiteralRecord] = Field(default_factory=list)
    comments: list[LiteralRecord] = Field(default_factory=list)
    definitions: list[LiteralRecord] = Field(default_factory=list)
    domain: list[str] = Field(default_factory=list)
    range: list[str] = Field(default_factory=list)
    functional: bool = False
    inverseFunctional: bool = False
    symmetric: bool = False
    asymmetric: bool = False
    transitive: bool = False
    reflexive: bool = False
    irreflexive: bool = False


class DatatypePropertyPayload(BaseModel):
    iri: str
    label: str | None = None
    labels: list[LiteralRecord] = Field(default_factory=list)
    comments: list[LiteralRecord] = Field(default_factory=list)
    definitions: list[LiteralRecord] = Field(default_factory=list)
    domain: list[str] = Field(default_factory=list)
    range: list[str] = Field(default_factory=list)
    functional: bool = False


class IndividualPayload(BaseModel):
    iri: str
    classes: list[str]
    label: str | None = None
    labels: list[LiteralRecord] = Field(default_factory=list)
    literals: list[PropertyLiteral] = Field(default_factory=list)


class RelPayload(BaseModel):
    subject: str
    object: str
    property: str

router = APIRouter(prefix="/ontologies", tags=["ontologies"])


def _service(request: Request) -> OntologyService:
    service: OntologyService = request.app.state.ontology_service
    return service


@router.get("")
async def list_ontologies(request: Request) -> list[dict[str, Any]]:
    svc = _service(request)
    ontologies = await svc.list()
    out: list[dict[str, Any]] = []
    for o in ontologies:
        stats = await svc.stats(o.slug)
        d = o.to_dict()
        d["stats"] = stats.__dict__
        out.append(d)
    return out


@router.post("", status_code=201, dependencies=[Depends(require_role(Role.ARCHITECT))])
async def create_ontology(
    request: Request,
    slug: str,
    role: str,
    hub_slug: str | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    try:
        ont = await _service(request).create(slug=slug, role=role, hub_slug=hub_slug, label=label)
        return ont.to_dict()
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.post("/import", status_code=201, dependencies=[Depends(require_role(Role.ARCHITECT))])
async def import_ontology(
    request: Request,
    slug: str = Form(...),
    role: str = Form("spoke"),
    hub_slug: str | None = Form(None),
    label: str | None = Form(None),
    format: str = Form("turtle"),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    fmt = format.strip().lower()
    if fmt not in _ALLOWED_RDF_FORMATS:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "unsupported_format",
                "message": f"format '{format}' not supported",
                "allowed": sorted(_ALLOWED_RDF_FORMATS),
            },
        )
    data = await file.read(_MAX_IMPORT_BYTES + 1)
    if len(data) > _MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "file_too_large",
                "message": f"upload exceeds {_MAX_IMPORT_BYTES} bytes",
            },
        )
    try:
        ont, stats = await _service(request).import_rdf(
            slug=slug,
            role=role,
            hub_slug=hub_slug,
            rdf_bytes=data,
            format=fmt,
            source=file.filename,
            label=label,
        )
        return {"ontology": ont.to_dict(), "stats": stats.__dict__}
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.get("/{slug}")
async def get_ontology(slug: str, request: Request) -> dict[str, Any]:
    try:
        ont = await _service(request).get_by_slug(slug)
        stats = await _service(request).stats(slug)
        return {**ont.to_dict(), "stats": stats.__dict__}
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.get("/{slug}/classes")
async def list_classes(
    slug: str,
    request: Request,
    tree: bool = Query(True, description="Return entries with parent pointers for tree rendering"),
) -> list[dict[str, Any]]:
    try:
        return await _service(request).class_tree(slug)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.get("/{slug}/export")
async def export_ontology(
    slug: str,
    request: Request,
    format: str = Query("turtle"),
) -> Response:
    try:
        data = await _service(request).export_rdf(slug, format=format)
        media_types = {
            "turtle": "text/turtle",
            "ttl": "text/turtle",
            "xml": "application/rdf+xml",
            "json-ld": "application/ld+json",
            "nt": "application/n-triples",
        }
        return Response(content=data, media_type=media_types.get(format, "text/plain"))
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.delete("/{slug}", status_code=204, dependencies=[Depends(require_role(Role.ARCHITECT))])
async def delete_ontology(slug: str, request: Request) -> Response:
    try:
        await _service(request).delete(slug)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


# ---- Class CRUD --------------------------------------------------------------


@router.get("/{slug}/classes/detail")
async def get_class(slug: str, iri: str, request: Request) -> dict[str, Any]:
    try:
        return await _service(request).get_class(slug, iri)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.post(
    "/{slug}/classes",
    status_code=201,
    dependencies=[Depends(require_role(Role.ARCHITECT, Role.SME))],
)
async def upsert_class(
    slug: str, payload: ClassPayload, request: Request
) -> dict[str, Any]:
    try:
        return await _service(request).upsert_class(
            slug,
            iri=payload.iri,
            label=payload.label,
            labels=[r.model_dump() for r in payload.labels],
            comments=[r.model_dump() for r in payload.comments],
            definitions=[r.model_dump() for r in payload.definitions],
            pref_labels=[r.model_dump() for r in payload.prefLabels],
            alt_labels=[r.model_dump() for r in payload.altLabels],
            parents=payload.parents,
            deprecated=payload.deprecated,
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.delete(
    "/{slug}/classes",
    status_code=204,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def delete_class(slug: str, iri: str, request: Request) -> Response:
    try:
        await _service(request).delete_class(slug, iri)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


# ---- Property CRUD -----------------------------------------------------------


@router.get("/{slug}/object-properties")
async def list_object_properties(slug: str, request: Request) -> list[dict[str, Any]]:
    try:
        return await _service(request).list_object_properties(slug)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.get("/{slug}/datatype-properties")
async def list_datatype_properties(slug: str, request: Request) -> list[dict[str, Any]]:
    try:
        return await _service(request).list_datatype_properties(slug)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.post(
    "/{slug}/object-properties",
    status_code=201,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def upsert_object_property(
    slug: str, payload: ObjectPropertyPayload, request: Request
) -> dict[str, str]:
    try:
        await _service(request).upsert_object_property(
            slug,
            iri=payload.iri,
            label=payload.label,
            labels=[r.model_dump() for r in payload.labels],
            comments=[r.model_dump() for r in payload.comments],
            definitions=[r.model_dump() for r in payload.definitions],
            domain=payload.domain,
            range_=payload.range,
            functional=payload.functional,
            inverse_functional=payload.inverseFunctional,
            symmetric=payload.symmetric,
            asymmetric=payload.asymmetric,
            transitive=payload.transitive,
            reflexive=payload.reflexive,
            irreflexive=payload.irreflexive,
        )
        return {"iri": payload.iri}
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.post(
    "/{slug}/datatype-properties",
    status_code=201,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def upsert_datatype_property(
    slug: str, payload: DatatypePropertyPayload, request: Request
) -> dict[str, str]:
    try:
        await _service(request).upsert_datatype_property(
            slug,
            iri=payload.iri,
            label=payload.label,
            labels=[r.model_dump() for r in payload.labels],
            comments=[r.model_dump() for r in payload.comments],
            definitions=[r.model_dump() for r in payload.definitions],
            domain=payload.domain,
            range_=payload.range,
            functional=payload.functional,
        )
        return {"iri": payload.iri}
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.delete(
    "/{slug}/object-properties",
    status_code=204,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def delete_object_property(slug: str, iri: str, request: Request) -> Response:
    try:
        await _service(request).delete_object_property(slug, iri)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.delete(
    "/{slug}/datatype-properties",
    status_code=204,
    dependencies=[Depends(require_role(Role.ARCHITECT))],
)
async def delete_datatype_property(slug: str, iri: str, request: Request) -> Response:
    try:
        await _service(request).delete_datatype_property(slug, iri)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


# ---- Individual CRUD ---------------------------------------------------------


@router.get("/{slug}/individuals")
async def list_individuals(
    slug: str, request: Request, class_iri: str | None = Query(None, alias="class")
) -> list[dict[str, Any]]:
    try:
        return await _service(request).list_individuals(slug, klass=class_iri)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.get("/{slug}/individuals/detail")
async def get_individual(slug: str, iri: str, request: Request) -> dict[str, Any]:
    try:
        return await _service(request).get_individual(slug, iri)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.post(
    "/{slug}/individuals",
    status_code=201,
    dependencies=[Depends(require_role(Role.ARCHITECT, Role.SME))],
)
async def upsert_individual(
    slug: str, payload: IndividualPayload, request: Request
) -> dict[str, Any]:
    try:
        return await _service(request).upsert_individual(
            slug,
            iri=payload.iri,
            classes=payload.classes,
            label=payload.label,
            labels=[r.model_dump() for r in payload.labels],
            literals=[l.model_dump() for l in payload.literals],
        )
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.post(
    "/{slug}/individuals/relate",
    status_code=201,
    dependencies=[Depends(require_role(Role.ARCHITECT, Role.SME))],
)
async def relate_individuals(
    slug: str, payload: RelPayload, request: Request
) -> dict[str, str]:
    try:
        await _service(request).add_individual_rel(
            slug, subj=payload.subject, obj=payload.object, property_iri=payload.property
        )
        return {"subject": payload.subject, "object": payload.object, "property": payload.property}
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})


@router.delete(
    "/{slug}/individuals",
    status_code=204,
    dependencies=[Depends(require_role(Role.ARCHITECT, Role.SME))],
)
async def delete_individual(slug: str, iri: str, request: Request) -> Response:
    try:
        await _service(request).delete_individual(slug, iri)
        return Response(status_code=204)
    except DomainError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code, "message": str(exc)})
