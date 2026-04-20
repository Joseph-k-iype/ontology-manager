"""Ontology CRUD service.

Stores ontology metadata in a small SQLite table alongside the graph data in
FalkorDB. Metadata is the kind of thing that wants relational semantics
(role, hub linkage, versions, owners); ontology content lives in FalkorDB.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiosqlite

from app.core.exceptions import ConflictError, NotFoundError, ValidationFailed
from app.core.logging import get_logger
from app.falkor.client import FalkorClient
from app.falkor.cypher_builder import (
    count_instances,
    count_subclasses,
    delete_class,
    delete_datatype_property,
    delete_individual,
    delete_object_property,
    get_class_detail,
    merge_class,
    merge_datatype_property,
    merge_individual,
    merge_instance_of,
    merge_object_property,
    merge_rel_between_individuals,
    merge_subclass_of,
    sanitize_label,
    set_literals_on_individual,
)
from app.rdf_bridge.mapper import ImportStats, RDFToLPGMapper
from app.rdf_bridge.parser import parse_rdf_bytes
from app.rdf_bridge.serializer import LPGToRDFSerializer

log = get_logger(__name__)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


@dataclass
class Ontology:
    id: int
    slug: str
    iri: str | None
    role: str  # "hub" | "spoke" | "core"
    hub_slug: str | None
    label: str | None
    version: str | None
    created_at: str
    updated_at: str

    def graph_key(self) -> str:
        return f"onto:{self.slug}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "slug": self.slug,
            "iri": self.iri,
            "role": self.role,
            "hubSlug": self.hub_slug,
            "label": self.label,
            "version": self.version,
            "graphKey": self.graph_key(),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


@dataclass
class OntologyStats:
    classes: int = 0
    object_properties: int = 0
    datatype_properties: int = 0
    individuals: int = 0


class OntologyService:
    def __init__(self, falkor: FalkorClient, sqlite_path: str | Path) -> None:
        self._falkor = falkor
        self._sqlite_path = str(sqlite_path)
        self._mapper = RDFToLPGMapper(falkor)
        self._serializer = LPGToRDFSerializer(falkor)
        self._prov: Any = None
        self._anchor_repo: Any = None

    def set_prov(self, prov: Any) -> None:
        """Attach the PROV-O recorder; no-op if unset (e.g. in tests)."""
        self._prov = prov

    def set_anchor_repo(self, anchor_repo: Any) -> None:
        """Attach the workspace AnchorRepo so imports auto-anchor to :Thing."""
        self._anchor_repo = anchor_repo

    async def _record_prov(
        self,
        type: str,
        *,
        target_slug: str | None = None,
        target_iri: str | None = None,
        actor: str = "system",
        role: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        if self._prov is None:
            return
        try:
            await self._prov.record(
                type=type,
                target_slug=target_slug,
                target_iri=target_iri,
                actor=actor,
                role=role,
                payload=payload,
            )
        except Exception as exc:  # noqa: BLE001 — prov is best-effort
            log.warning("prov.record_failed", type=type, err=str(exc))

    async def init_db(self) -> None:
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.executescript(
                """
                CREATE TABLE IF NOT EXISTS ontologies (
                    id         INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug       TEXT NOT NULL UNIQUE,
                    iri        TEXT,
                    role       TEXT NOT NULL,
                    hub_slug   TEXT,
                    label      TEXT,
                    version    TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_ontologies_role ON ontologies(role);
                """
            )
            await db.commit()

    # -------- CRUD --------

    async def list(self) -> list[Ontology]:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            rows = await (await db.execute("SELECT * FROM ontologies ORDER BY role, slug")).fetchall()
        return [_row_to_ontology(r) for r in rows]

    async def get_by_slug(self, slug: str) -> Ontology:
        async with aiosqlite.connect(self._sqlite_path) as db:
            db.row_factory = aiosqlite.Row
            row = await (await db.execute("SELECT * FROM ontologies WHERE slug = ?", (slug,))).fetchone()
        if row is None:
            raise NotFoundError(f"Ontology not found: {slug}")
        return _row_to_ontology(row)

    async def create(
        self,
        *,
        slug: str,
        role: str,
        hub_slug: str | None = None,
        iri: str | None = None,
        label: str | None = None,
        version: str | None = None,
    ) -> Ontology:
        _validate_slug(slug)
        if role not in ("hub", "spoke", "core"):
            raise ValidationFailed(f"Invalid role: {role}")
        async with aiosqlite.connect(self._sqlite_path) as db:
            try:
                await db.execute(
                    "INSERT INTO ontologies (slug, iri, role, hub_slug, label, version) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (slug, iri, role, hub_slug, label, version),
                )
                await db.commit()
            except aiosqlite.IntegrityError as exc:
                raise ConflictError(f"Ontology slug already exists: {slug}") from exc
        result = await self.get_by_slug(slug)
        await self._record_prov(
            "ontology.create",
            target_slug=slug,
            payload={"role": role, "hubSlug": hub_slug, "label": label},
        )
        return result

    async def delete(self, slug: str) -> None:
        ont = await self.get_by_slug(slug)
        await self._falkor.drop_graph(ont.graph_key())
        async with aiosqlite.connect(self._sqlite_path) as db:
            await db.execute("DELETE FROM ontologies WHERE slug = ?", (slug,))
            await db.commit()
        await self._record_prov("ontology.delete", target_slug=slug)

    # -------- RDF import / export --------

    async def import_rdf(
        self,
        *,
        slug: str,
        role: str,
        hub_slug: str | None,
        rdf_bytes: bytes,
        format: str = "turtle",
        source: str | None = None,
        label: str | None = None,
    ) -> tuple[Ontology, ImportStats]:
        """Parse RDF, create ontology metadata, import into FalkorDB."""
        rdf = parse_rdf_bytes(rdf_bytes, format=format)

        # Pull the ontology IRI from an owl:Ontology declaration if present.
        from rdflib import URIRef
        from rdflib.namespace import OWL

        ontology_iri: str | None = None
        for subj in rdf.subjects(predicate=None, object=OWL.Ontology):
            if isinstance(subj, URIRef):
                ontology_iri = str(subj)
                break

        # Create ontology metadata first (fails fast on slug conflict).
        ont = await self.create(
            slug=slug,
            role=role,
            hub_slug=hub_slug,
            iri=ontology_iri,
            label=label,
        )

        stats = await self._mapper.import_graph(
            ont.graph_key(), rdf, source=source or ontology_iri or slug
        )

        # Phase 10: auto-anchor spoke roots to :Thing so everything rolls up.
        if self._anchor_repo is not None and role in ("spoke", "hub"):
            try:
                from app.core_ontology.anchor import auto_anchor_spoke

                await auto_anchor_spoke(
                    falkor=self._falkor,
                    anchor_repo=self._anchor_repo,
                    spoke_slug=slug,
                    spoke_graph_key=ont.graph_key(),
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("auto_anchor.failed", slug=slug, err=str(exc))
        return ont, stats

    async def export_rdf(self, slug: str, format: str = "turtle") -> bytes:
        ont = await self.get_by_slug(slug)
        graph = await self._serializer.serialize(ont.graph_key())
        serialized = graph.serialize(format=format)
        return serialized.encode("utf-8") if isinstance(serialized, str) else serialized

    # -------- Class queries --------

    async def class_tree(self, slug: str) -> list[dict[str, Any]]:
        ont = await self.get_by_slug(slug)
        rows = await self._falkor.query(
            ont.graph_key(),
            "MATCH (c:Class) "
            "OPTIONAL MATCH (c)-[:SUBCLASS_OF]->(p:Class) "
            "RETURN c.iri AS iri, c.label AS label, c.definitionsJson AS definitions, "
            "c.commentsJson AS comments, p.iri AS parent",
        )
        return [
            {
                "iri": r["iri"],
                "label": r["label"] or _local(r["iri"]),
                "definition": _first_value(r.get("definitions")) or _first_value(r.get("comments")),
                "parent": r.get("parent"),
            }
            for r in rows
        ]

    # -------- Class CRUD --------

    async def get_class(self, slug: str, iri: str) -> dict[str, Any]:
        ont = await self.get_by_slug(slug)
        rows = await self._falkor.query(ont.graph_key(), get_class_detail(), {"iri": iri})
        if not rows:
            raise NotFoundError(f"Class not found: {iri}")
        r = rows[0]
        return {
            "iri": r["iri"],
            "label": r.get("label"),
            "labels": _decode_json(r.get("labels")),
            "comments": _decode_json(r.get("comments")),
            "definitions": _decode_json(r.get("definitions")),
            "prefLabels": _decode_json(r.get("prefLabels")),
            "altLabels": _decode_json(r.get("altLabels")),
            "deprecated": bool(r.get("deprecated")),
            "parents": [p for p in (r.get("parents") or []) if p],
        }

    async def upsert_class(
        self,
        slug: str,
        *,
        iri: str,
        label: str | None = None,
        labels: list[dict[str, Any]] | None = None,
        comments: list[dict[str, Any]] | None = None,
        definitions: list[dict[str, Any]] | None = None,
        pref_labels: list[dict[str, Any]] | None = None,
        alt_labels: list[dict[str, Any]] | None = None,
        parents: list[str] | None = None,
        deprecated: bool = False,
    ) -> dict[str, Any]:
        ont = await self.get_by_slug(slug)
        _validate_iri(iri)

        effective_label = label
        if effective_label is None and labels:
            effective_label = _pick_label_scalar(labels)

        await self._falkor.query(
            ont.graph_key(),
            merge_class(),
            {
                "iri": iri,
                "label": effective_label,
                "labelsJson": json.dumps(labels or []),
                "commentsJson": json.dumps(comments or []),
                "definitionsJson": json.dumps(definitions or []),
                "prefLabelsJson": json.dumps(pref_labels or []),
                "altLabelsJson": json.dumps(alt_labels or []),
                "deprecated": deprecated,
                "namespace": _namespace_of_iri(iri),
            },
        )
        # Replace parent edges.
        if parents is not None:
            # Guard against self-loop cycles. Full cycle detection is delegated
            # to the reasoner; we only reject the trivial 1-hop cycle here.
            if iri in parents:
                raise ValidationFailed("A class cannot be its own superclass")
            await self._falkor.query(
                ont.graph_key(),
                "MATCH (c:Class {iri: $iri})-[r:SUBCLASS_OF]->(:Class) "
                "WHERE coalesce(r.inferred, false) = false DELETE r",
                {"iri": iri},
            )
            for parent_iri in parents:
                await self.upsert_class_shell(slug, parent_iri)
                await self._falkor.query(
                    ont.graph_key(),
                    merge_subclass_of(),
                    {"child": iri, "parent": parent_iri, "inferred": False, "source": "user"},
                )
        detail = await self.get_class(slug, iri)
        await self._record_prov(
            "ontology.upsertClass",
            target_slug=slug,
            target_iri=iri,
            payload={"label": effective_label, "parents": parents or []},
        )
        return detail

    async def upsert_class_shell(self, slug: str, iri: str) -> None:
        """Ensure a :Class node exists for `iri` without overwriting content."""
        ont = await self.get_by_slug(slug)
        rows = await self._falkor.query(
            ont.graph_key(), "MATCH (c:Class {iri: $iri}) RETURN c.iri AS iri", {"iri": iri}
        )
        if rows:
            return
        await self._falkor.query(
            ont.graph_key(),
            merge_class(),
            {
                "iri": iri,
                "label": None,
                "labelsJson": "[]",
                "commentsJson": "[]",
                "definitionsJson": "[]",
                "prefLabelsJson": "[]",
                "altLabelsJson": "[]",
                "deprecated": False,
                "namespace": _namespace_of_iri(iri),
            },
        )

    async def delete_class(self, slug: str, iri: str) -> None:
        ont = await self.get_by_slug(slug)
        # Refuse if class has subclasses or instances.
        sub_rows = await self._falkor.query(ont.graph_key(), count_subclasses(), {"iri": iri})
        if sub_rows and sub_rows[0].get("n"):
            raise ConflictError(
                f"Cannot delete class {iri}: it has {sub_rows[0]['n']} subclass(es)."
            )
        inst_rows = await self._falkor.query(ont.graph_key(), count_instances(), {"iri": iri})
        if inst_rows and inst_rows[0].get("n"):
            raise ConflictError(
                f"Cannot delete class {iri}: it has {inst_rows[0]['n']} instance(s)."
            )
        await self._falkor.query(ont.graph_key(), delete_class(), {"iri": iri})
        await self._record_prov(
            "ontology.deleteClass", target_slug=slug, target_iri=iri
        )

    # -------- Property CRUD --------

    async def upsert_object_property(
        self,
        slug: str,
        *,
        iri: str,
        label: str | None = None,
        labels: list[dict[str, Any]] | None = None,
        comments: list[dict[str, Any]] | None = None,
        definitions: list[dict[str, Any]] | None = None,
        domain: list[str] | None = None,
        range_: list[str] | None = None,
        functional: bool = False,
        inverse_functional: bool = False,
        symmetric: bool = False,
        asymmetric: bool = False,
        transitive: bool = False,
        reflexive: bool = False,
        irreflexive: bool = False,
    ) -> None:
        ont = await self.get_by_slug(slug)
        _validate_iri(iri)
        await self._falkor.query(
            ont.graph_key(),
            merge_object_property(),
            {
                "iri": iri,
                "label": label or (_pick_label_scalar(labels) if labels else None),
                "labelsJson": json.dumps(labels or []),
                "commentsJson": json.dumps(comments or []),
                "definitionsJson": json.dumps(definitions or []),
                "prefLabelsJson": "[]",
                "altLabelsJson": "[]",
                "domain": domain or [],
                "range": range_ or [],
                "functional": functional,
                "inverseFunctional": inverse_functional,
                "symmetric": symmetric,
                "asymmetric": asymmetric,
                "transitive": transitive,
                "reflexive": reflexive,
                "irreflexive": irreflexive,
                "namespace": _namespace_of_iri(iri),
            },
        )

    async def upsert_datatype_property(
        self,
        slug: str,
        *,
        iri: str,
        label: str | None = None,
        labels: list[dict[str, Any]] | None = None,
        comments: list[dict[str, Any]] | None = None,
        definitions: list[dict[str, Any]] | None = None,
        domain: list[str] | None = None,
        range_: list[str] | None = None,
        functional: bool = False,
    ) -> None:
        ont = await self.get_by_slug(slug)
        _validate_iri(iri)
        await self._falkor.query(
            ont.graph_key(),
            merge_datatype_property(),
            {
                "iri": iri,
                "label": label or (_pick_label_scalar(labels) if labels else None),
                "labelsJson": json.dumps(labels or []),
                "commentsJson": json.dumps(comments or []),
                "definitionsJson": json.dumps(definitions or []),
                "prefLabelsJson": "[]",
                "altLabelsJson": "[]",
                "domain": domain or [],
                "range": range_ or [],
                "functional": functional,
                "namespace": _namespace_of_iri(iri),
            },
        )

    async def delete_object_property(self, slug: str, iri: str) -> None:
        ont = await self.get_by_slug(slug)
        await self._falkor.query(ont.graph_key(), delete_object_property(), {"iri": iri})

    async def delete_datatype_property(self, slug: str, iri: str) -> None:
        ont = await self.get_by_slug(slug)
        await self._falkor.query(ont.graph_key(), delete_datatype_property(), {"iri": iri})

    async def list_object_properties(self, slug: str) -> list[dict[str, Any]]:
        ont = await self.get_by_slug(slug)
        rows = await self._falkor.query(
            ont.graph_key(),
            "MATCH (p:ObjectProperty) "
            "RETURN p.iri AS iri, p.label AS label, p.definitionsJson AS definitions, "
            "p.domain AS domain, p.range AS range, "
            "coalesce(p.functional, false) AS functional, "
            "coalesce(p.symmetric, false) AS symmetric, "
            "coalesce(p.transitive, false) AS transitive",
        )
        return [
            {
                "iri": r["iri"],
                "label": r.get("label") or _local(r["iri"]),
                "definition": _first_value(r.get("definitions")),
                "domain": list(r.get("domain") or []),
                "range": list(r.get("range") or []),
                "functional": bool(r.get("functional")),
                "symmetric": bool(r.get("symmetric")),
                "transitive": bool(r.get("transitive")),
            }
            for r in rows
        ]

    async def list_datatype_properties(self, slug: str) -> list[dict[str, Any]]:
        ont = await self.get_by_slug(slug)
        rows = await self._falkor.query(
            ont.graph_key(),
            "MATCH (p:DatatypeProperty) "
            "RETURN p.iri AS iri, p.label AS label, p.definitionsJson AS definitions, "
            "p.domain AS domain, p.range AS range, "
            "coalesce(p.functional, false) AS functional",
        )
        return [
            {
                "iri": r["iri"],
                "label": r.get("label") or _local(r["iri"]),
                "definition": _first_value(r.get("definitions")),
                "domain": list(r.get("domain") or []),
                "range": list(r.get("range") or []),
                "functional": bool(r.get("functional")),
            }
            for r in rows
        ]

    # -------- Individual CRUD --------

    async def upsert_individual(
        self,
        slug: str,
        *,
        iri: str,
        classes: list[str],
        label: str | None = None,
        labels: list[dict[str, Any]] | None = None,
        literals: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create or update an Individual with its type assertions and literals.

        `literals` is a list of {property, value, datatype?, lang?}.
        Object-property assertions between individuals are added via `add_individual_rel`.
        """
        ont = await self.get_by_slug(slug)
        _validate_iri(iri)
        if not classes:
            raise ValidationFailed("An individual must declare at least one class")
        for cls in classes:
            await self.upsert_class_shell(slug, cls)

        extra_labels = sorted({sanitize_label(c) for c in classes})
        await self._falkor.query(
            ont.graph_key(),
            merge_individual(extra_labels),
            {
                "iri": iri,
                "label": label or (_pick_label_scalar(labels) if labels else None),
                "labelsJson": json.dumps(labels or []),
                "classes": classes,
            },
        )
        for cls in classes:
            await self._falkor.query(
                ont.graph_key(),
                merge_instance_of(),
                {"individual": iri, "klass": cls, "source": "user"},
            )
        if literals is not None:
            await self._falkor.query(
                ont.graph_key(),
                set_literals_on_individual(),
                {"iri": iri, "literalsJson": json.dumps(literals)},
            )
        return await self.get_individual(slug, iri)

    async def add_individual_rel(
        self, slug: str, *, subj: str, obj: str, property_iri: str
    ) -> None:
        ont = await self.get_by_slug(slug)
        await self._falkor.query(
            ont.graph_key(),
            merge_rel_between_individuals(),
            {"subj": subj, "obj": obj, "property": property_iri, "source": "user"},
        )

    async def get_individual(self, slug: str, iri: str) -> dict[str, Any]:
        ont = await self.get_by_slug(slug)
        rows = await self._falkor.query(
            ont.graph_key(),
            "MATCH (i:Individual {iri: $iri}) "
            "RETURN i.iri AS iri, i.label AS label, i.labelsJson AS labels, "
            "i.classes AS classes, i.literalsJson AS literals",
            {"iri": iri},
        )
        if not rows:
            raise NotFoundError(f"Individual not found: {iri}")
        r = rows[0]
        return {
            "iri": r["iri"],
            "label": r.get("label"),
            "labels": _decode_json(r.get("labels")),
            "classes": r.get("classes") or [],
            "literals": _decode_json(r.get("literals")),
        }

    async def list_individuals(self, slug: str, klass: str | None = None) -> list[dict[str, Any]]:
        ont = await self.get_by_slug(slug)
        if klass:
            rows = await self._falkor.query(
                ont.graph_key(),
                "MATCH (i:Individual)-[:INSTANCE_OF]->(:Class {iri: $klass}) "
                "RETURN i.iri AS iri, i.label AS label, i.classes AS classes",
                {"klass": klass},
            )
        else:
            rows = await self._falkor.query(
                ont.graph_key(),
                "MATCH (i:Individual) RETURN i.iri AS iri, i.label AS label, i.classes AS classes",
            )
        return [
            {
                "iri": r["iri"],
                "label": r.get("label") or _local(r["iri"]),
                "classes": r.get("classes") or [],
            }
            for r in rows
        ]

    async def delete_individual(self, slug: str, iri: str) -> None:
        ont = await self.get_by_slug(slug)
        await self._falkor.query(ont.graph_key(), delete_individual(), {"iri": iri})

    async def stats(self, slug: str) -> OntologyStats:
        ont = await self.get_by_slug(slug)
        rows = await self._falkor.query(
            ont.graph_key(),
            """
            OPTIONAL MATCH (c:Class) WITH count(c) AS classes
            OPTIONAL MATCH (p:ObjectProperty) WITH classes, count(p) AS op
            OPTIONAL MATCH (d:DatatypeProperty) WITH classes, op, count(d) AS dp
            OPTIONAL MATCH (i:Individual) WITH classes, op, dp, count(i) AS ind
            RETURN classes, op, dp, ind
            """,
        )
        if not rows:
            return OntologyStats()
        r = rows[0]
        return OntologyStats(
            classes=r.get("classes") or 0,
            object_properties=r.get("op") or 0,
            datatype_properties=r.get("dp") or 0,
            individuals=r.get("ind") or 0,
        )


# ---------- helpers ----------


def _validate_slug(slug: str) -> None:
    if not _SLUG_RE.match(slug):
        raise ValidationFailed(
            f"Invalid slug: {slug!r}. Must match {_SLUG_RE.pattern}."
        )


def _row_to_ontology(row: aiosqlite.Row) -> Ontology:
    return Ontology(
        id=row["id"],
        slug=row["slug"],
        iri=row["iri"],
        role=row["role"],
        hub_slug=row["hub_slug"],
        label=row["label"],
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _local(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[-1]
    return iri.rsplit("/", 1)[-1] or iri


_IRI_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:[^\s<>\"]+$")


def _validate_iri(iri: str) -> None:
    """Reject obviously malformed IRIs. Full IRI validation is rdflib's job on re-parse."""
    if not iri or not _IRI_RE.match(iri):
        raise ValidationFailed(f"Invalid IRI: {iri!r}")


def _namespace_of_iri(iri: str) -> str:
    if "#" in iri:
        return iri.rsplit("#", 1)[0] + "#"
    return iri.rsplit("/", 1)[0] + "/"


def _pick_label_scalar(labels: list[dict[str, Any]]) -> str | None:
    """Return the en-tagged label if present, else the first; mirrors mapper _labels_for."""
    first = None
    for rec in labels:
        if not isinstance(rec, dict):
            continue
        val = rec.get("value")
        if first is None and val:
            first = val
        lang = rec.get("lang") or ""
        if lang.startswith("en"):
            return val
    return first


def _decode_json(raw: Any) -> list[dict[str, Any]]:
    if not raw or not isinstance(raw, str):
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [r for r in parsed if isinstance(r, dict)] if isinstance(parsed, list) else []


def _first_value(json_str: Any) -> str | None:
    """Return the English (or first) value.value from a JSON-encoded record array."""
    if not json_str or not isinstance(json_str, str):
        return None
    try:
        records = json.loads(json_str)
    except json.JSONDecodeError:
        return None
    if not isinstance(records, list):
        return None
    first = None
    for rec in records:
        if not isinstance(rec, dict):
            continue
        if first is None:
            first = rec.get("value")
        lang = rec.get("lang") or ""
        if lang.startswith("en"):
            return rec.get("value")
    return first
