"""Cached schema-summary builder.

Emits one line per class / property for prompt-time context. Target budget
≈ 4k tokens for a gist-sized ontology. Full TTL is way too large for the
1024-token prompt-cache floor to pay off.

Cache key is SHA256 of the summary body; invalidation is simply "on write,
bump a counter". Callers should check `LPGSchemaContext.fingerprint` and
rebuild when it doesn't match what they cached.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService


@dataclass
class SchemaContext:
    slug: str
    summary: str
    fingerprint: str


class SchemaContextBuilder:
    def __init__(
        self, falkor: FalkorClient, ontology: OntologyService
    ) -> None:
        self._falkor = falkor
        self._ontology = ontology
        self._cache: dict[str, SchemaContext] = {}

    async def get(self, slug: str) -> SchemaContext:
        ont = await self._ontology.get_by_slug(slug)
        classes = await self._falkor.query(
            ont.graph_key(),
            "MATCH (c:Class) "
            "OPTIONAL MATCH (c)-[:SUBCLASS_OF]->(p:Class) "
            "RETURN c.iri AS iri, c.label AS label, "
            "c.definitionsJson AS definitions, c.commentsJson AS comments, "
            "collect(p.iri) AS parents",
        )
        object_props = await self._falkor.query(
            ont.graph_key(),
            "MATCH (p:ObjectProperty) "
            "OPTIONAL MATCH (p)-[:DOMAIN]->(d) "
            "OPTIONAL MATCH (p)-[:RANGE]->(r) "
            "RETURN p.iri AS iri, p.label AS label, "
            "p.definitionsJson AS definitions, p.commentsJson AS comments, "
            "collect(DISTINCT d.iri) AS domain, collect(DISTINCT r.iri) AS range",
        )
        datatype_props = await self._falkor.query(
            ont.graph_key(),
            "MATCH (p:DatatypeProperty) "
            "OPTIONAL MATCH (p)-[:DOMAIN]->(d) "
            "OPTIONAL MATCH (p)-[:RANGE]->(r) "
            "RETURN p.iri AS iri, p.label AS label, "
            "p.definitionsJson AS definitions, p.commentsJson AS comments, "
            "collect(DISTINCT d.iri) AS domain, collect(DISTINCT r.iri) AS range",
        )

        lines: list[str] = [
            f"# Ontology: {slug} ({ont.role}), iri={ont.iri or '-'}",
            "# Classes (iri | label | parents | definition)",
        ]
        for c in classes:
            lines.append(
                _line(
                    c["iri"],
                    c.get("label"),
                    [p for p in (c.get("parents") or []) if p],
                    _first_def(c.get("definitions")) or _first_def(c.get("comments")),
                )
            )
        lines.append("# Object properties (iri | label | domain → range | definition)")
        for p in object_props:
            lines.append(
                _prop_line(
                    p["iri"],
                    p.get("label"),
                    [x for x in (p.get("domain") or []) if x],
                    [x for x in (p.get("range") or []) if x],
                    _first_def(p.get("definitions")) or _first_def(p.get("comments")),
                )
            )
        lines.append(
            "# Datatype properties (iri | label | domain → datatype | definition)"
        )
        for p in datatype_props:
            lines.append(
                _prop_line(
                    p["iri"],
                    p.get("label"),
                    [x for x in (p.get("domain") or []) if x],
                    [x for x in (p.get("range") or []) if x],
                    _first_def(p.get("definitions")) or _first_def(p.get("comments")),
                )
            )

        body = "\n".join(lines)
        fingerprint = hashlib.sha256(body.encode("utf-8")).hexdigest()
        ctx = SchemaContext(slug=slug, summary=body, fingerprint=fingerprint)
        self._cache[slug] = ctx
        return ctx

    def invalidate(self, slug: str) -> None:
        self._cache.pop(slug, None)


def _first_def(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            decoded = json.loads(raw)
        except Exception:
            return raw
    else:
        decoded = raw
    if isinstance(decoded, list) and decoded:
        first = decoded[0]
        if isinstance(first, dict):
            val = first.get("value")
            if isinstance(val, str):
                return val.replace("\n", " ").strip()
        if isinstance(first, str):
            return first.replace("\n", " ").strip()
    return None


def _line(iri: str, label: Any, parents: list[str], definition: str | None) -> str:
    parts = [iri, str(label or ""), ",".join(parents) if parents else "-", definition or "-"]
    return " | ".join(parts)


def _prop_line(
    iri: str,
    label: Any,
    domain: list[str],
    range_: list[str],
    definition: str | None,
) -> str:
    domain_s = ",".join(domain) if domain else "-"
    range_s = ",".join(range_) if range_ else "-"
    parts = [iri, str(label or ""), f"{domain_s} → {range_s}", definition or "-"]
    return " | ".join(parts)
