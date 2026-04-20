"""authoring_assistant — conversational proposals for ontology edits.

Flow:

    START
      → gather_context   (parents, siblings, existing axioms)
      → draft_proposal   (LLM call; returns a JSON diff)
      → parse + sanitise (coerce into typed proposal; drop unknown IRIs)
    END

The output is a *proposal* — a diff the caller routes through the
catalog proposal workflow. Nothing is applied automatically. The
assistant can only reference classes/properties that currently exist
in the target ontology; freshly invented IRIs are allowed *only* as
the `newClass` being proposed.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.config import AppConfig
    from app.llm.client import LLMClient
    from app.ontology.service import OntologyService

try:
    from app.core.logging import get_logger
except ImportError:  # pragma: no cover
    def get_logger(name: str) -> logging.Logger:
        return logging.getLogger(name)

log = get_logger(__name__)

_AGENT_KEY = "authoring"


@dataclass
class AuthoringChange:
    op: str  # "addClass" | "addSubclass" | "addProperty" | "addRestriction"
    target: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"op": self.op, "target": dict(self.target)}


@dataclass
class AuthoringProposal:
    ontology_slug: str
    intent: str
    title: str
    summary: str
    changes: list[AuthoringChange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ontologySlug": self.ontology_slug,
            "intent": self.intent,
            "title": self.title,
            "summary": self.summary,
            "changes": [c.to_dict() for c in self.changes],
            "warnings": self.warnings,
            "error": self.error,
        }


_SYSTEM_PROMPT = (
    "You are a cautious ontology author. Given an intent and the current "
    "ontology's classes and properties, return STRICT JSON (no markdown) with "
    "keys `title`, `summary`, and `changes`. `changes` is a list of operations. "
    "Allowed ops: \n"
    "- addClass: {newIri, label, definition, parentIri?}. `parentIri` must be "
    "  one of the existing classes; if you want the new class to be a direct "
    "  child of the root, set it to null.\n"
    "- addSubclass: {childIri, parentIri}. Both must exist.\n"
    "- addProperty: {newIri, label, definition, kind (object|datatype), "
    "  domainIri?, rangeIri?}. `domainIri`/`rangeIri` must be existing classes.\n"
    "- addRestriction: {classIri, onPropertyIri, kind (some|all|exactly|min|max), "
    "  fillerIri?, count?}. `classIri` and `onPropertyIri` must exist.\n"
    "Only reference IRIs in the provided context, unless the op is `addClass` or "
    "`addProperty` (where `newIri` is the IRI being created).\n"
    "Return an empty `changes` list with a helpful warning in `summary` when the "
    "intent is too vague or conflicts with the existing model. Never apologise; "
    "never emit prose outside the JSON object."
)


class AuthoringAssistantAgent:
    """LLM-drafted proposal for a natural-language authoring intent.

    Pure LLM round-trip with deterministic sanitisation — mirrors
    `csv_to_ontology` and keeps langgraph as an optional dep. Safety:
    the sanitiser strips any change that references an IRI outside
    the supplied context (except the freshly-proposed IRIs).
    """

    def __init__(
        self,
        *,
        config: "AppConfig",
        llm: "LLMClient",
        ontology: "OntologyService",
    ) -> None:
        self._config = config
        self._llm = llm
        self._ontology = ontology

    def _agent_slot(self) -> str:
        return (
            _AGENT_KEY
            if _AGENT_KEY in self._config.llm.agents
            else next(iter(self._config.llm.agents))
        )

    async def propose(
        self, *, ontology_slug: str, intent: str, context_limit: int = 60
    ) -> AuthoringProposal:
        classes = await self._gather_classes(ontology_slug, limit=context_limit)
        properties = await self._gather_properties(
            ontology_slug, limit=context_limit
        )

        if not classes and not properties:
            return AuthoringProposal(
                ontology_slug=ontology_slug,
                intent=intent,
                title="",
                summary="Ontology has no classes yet — nothing to anchor changes against.",
                error="empty ontology",
            )

        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": _format_user_prompt(
                    slug=ontology_slug,
                    intent=intent,
                    classes=classes,
                    properties=properties,
                ),
            },
        ]

        try:
            result = await self._llm.chat(
                self._agent_slot(), messages, temperature=0.3
            )
        except Exception as exc:  # pragma: no cover
            log.warning("authoring_assistant.llm_failed %s", exc)
            return AuthoringProposal(
                ontology_slug=ontology_slug,
                intent=intent,
                title="",
                summary="LLM unavailable.",
                error=str(exc),
            )

        return self._parse_and_sanitise(
            ontology_slug=ontology_slug,
            intent=intent,
            content=result.content,
            known_classes={c["iri"] for c in classes},
            known_properties={p["iri"] for p in properties},
        )

    async def _gather_classes(
        self, ontology_slug: str, *, limit: int
    ) -> list[dict[str, Any]]:
        try:
            classes = await self._ontology.list_classes(ontology_slug)
        except Exception as exc:  # pragma: no cover - test env
            log.warning("authoring_assistant.list_classes_failed %s", exc)
            return []
        out: list[dict[str, Any]] = []
        for c in classes[:limit]:
            out.append(
                {
                    "iri": getattr(c, "iri", None),
                    "label": getattr(c, "label", None),
                    "parent": getattr(c, "parent", None),
                    "definition": (getattr(c, "definition", None) or "")[:160],
                }
            )
        return [c for c in out if c.get("iri")]

    async def _gather_properties(
        self, ontology_slug: str, *, limit: int
    ) -> list[dict[str, Any]]:
        lister = getattr(self._ontology, "list_properties", None)
        if lister is None:
            return []
        try:
            props = await lister(ontology_slug)
        except Exception as exc:  # pragma: no cover
            log.warning("authoring_assistant.list_properties_failed %s", exc)
            return []
        out: list[dict[str, Any]] = []
        for p in props[:limit]:
            out.append(
                {
                    "iri": getattr(p, "iri", None),
                    "label": getattr(p, "label", None),
                    "kind": getattr(p, "kind", None),
                    "domain": getattr(p, "domain", None),
                    "range": getattr(p, "range", None),
                }
            )
        return [p for p in out if p.get("iri")]

    def _parse_and_sanitise(
        self,
        *,
        ontology_slug: str,
        intent: str,
        content: str,
        known_classes: set[str],
        known_properties: set[str],
    ) -> AuthoringProposal:
        cleaned = _strip_fences(content)
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            return AuthoringProposal(
                ontology_slug=ontology_slug,
                intent=intent,
                title="",
                summary="",
                error=f"LLM JSON parse: {exc}",
            )

        title = str(data.get("title") or intent)[:120]
        summary = str(data.get("summary") or "")
        raw_changes = data.get("changes") or []
        changes: list[AuthoringChange] = []
        warnings: list[str] = []

        newly_declared_classes: set[str] = set()
        newly_declared_properties: set[str] = set()

        for raw in raw_changes:
            if not isinstance(raw, dict):
                continue
            op = str(raw.get("op") or "").strip()
            target = raw.get("target") or {}
            if not isinstance(target, dict):
                continue
            if op == "addClass":
                new_iri = target.get("newIri")
                parent = target.get("parentIri")
                if not new_iri:
                    warnings.append("skipped addClass without newIri")
                    continue
                if parent and parent not in known_classes and parent not in newly_declared_classes:
                    warnings.append(f"unknown parent {parent}; anchored to root")
                    target = {**target, "parentIri": None}
                newly_declared_classes.add(str(new_iri))
                changes.append(AuthoringChange(op=op, target=target))
            elif op == "addSubclass":
                child = target.get("childIri")
                parent = target.get("parentIri")
                if not child or not parent:
                    warnings.append("skipped addSubclass — missing child or parent")
                    continue
                if child not in known_classes and child not in newly_declared_classes:
                    warnings.append(f"skipped addSubclass — unknown child {child}")
                    continue
                if parent not in known_classes and parent not in newly_declared_classes:
                    warnings.append(f"skipped addSubclass — unknown parent {parent}")
                    continue
                changes.append(AuthoringChange(op=op, target=target))
            elif op == "addProperty":
                new_iri = target.get("newIri")
                kind = target.get("kind")
                if not new_iri or kind not in {"object", "datatype"}:
                    warnings.append("skipped addProperty — missing IRI or kind")
                    continue
                if target.get("domainIri") and target["domainIri"] not in known_classes and target["domainIri"] not in newly_declared_classes:
                    warnings.append(f"unknown domainIri {target['domainIri']}")
                    target = {**target, "domainIri": None}
                if (
                    kind == "object"
                    and target.get("rangeIri")
                    and target["rangeIri"] not in known_classes
                    and target["rangeIri"] not in newly_declared_classes
                ):
                    warnings.append(f"unknown rangeIri {target['rangeIri']}")
                    target = {**target, "rangeIri": None}
                newly_declared_properties.add(str(new_iri))
                changes.append(AuthoringChange(op=op, target=target))
            elif op == "addRestriction":
                cls = target.get("classIri")
                prop = target.get("onPropertyIri")
                kind = target.get("kind")
                if kind not in {"some", "all", "exactly", "min", "max"}:
                    warnings.append(f"skipped restriction with unknown kind {kind}")
                    continue
                if cls not in known_classes and cls not in newly_declared_classes:
                    warnings.append(f"skipped restriction — unknown classIri {cls}")
                    continue
                if (
                    prop not in known_properties
                    and prop not in newly_declared_properties
                ):
                    warnings.append(
                        f"skipped restriction — unknown propertyIri {prop}"
                    )
                    continue
                changes.append(AuthoringChange(op=op, target=target))
            else:
                warnings.append(f"unknown op {op!r} — dropped")

        return AuthoringProposal(
            ontology_slug=ontology_slug,
            intent=intent,
            title=title,
            summary=summary,
            changes=changes,
            warnings=warnings,
        )


def _format_user_prompt(
    *,
    slug: str,
    intent: str,
    classes: list[dict[str, Any]],
    properties: list[dict[str, Any]],
) -> str:
    class_lines = [
        f"- {c['iri']} \"{c.get('label') or ''}\""
        + (f" < {c['parent']}" if c.get("parent") else "")
        + (f" :: {c['definition']}" if c.get("definition") else "")
        for c in classes
    ]
    prop_lines = [
        f"- {p['iri']} ({p.get('kind') or '?'}) \"{p.get('label') or ''}\""
        + (f" dom={p['domain']}" if p.get("domain") else "")
        + (f" rng={p['range']}" if p.get("range") else "")
        for p in properties
    ]
    return (
        f"Ontology: {slug}\n"
        f"Intent: {intent}\n\n"
        f"Classes in context ({len(classes)}):\n"
        + "\n".join(class_lines) + "\n\n"
        f"Properties in context ({len(properties)}):\n"
        + "\n".join(prop_lines) + "\n"
    )


_FENCE = re.compile(r"^```[a-z]*|```$", re.IGNORECASE | re.MULTILINE)


def _strip_fences(content: str) -> str:
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = _FENCE.sub("", cleaned).strip()
    return cleaned
