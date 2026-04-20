"""Typed records for the business glossary."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class GlossaryStatus(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    DEPRECATED = "deprecated"


@dataclass
class GlossaryStatusRecord:
    """Steward-maintained workflow state for a single glossary term."""

    term_iri: str
    status: GlossaryStatus
    actor: str
    note: str | None
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "termIri": self.term_iri,
            "status": self.status.value,
            "actor": self.actor,
            "note": self.note,
            "updatedAt": self.updated_at,
        }


@dataclass
class GlossaryTerm:
    """A SKOS-shaped view of a class / concept.

    Kind is either ``class`` (OWL class) or ``concept`` (SKOS concept).
    Status defaults to ``proposed`` when the steward has not yet
    touched it — we don't write a row for every term up front.
    """

    iri: str
    kind: str
    ontology_slug: str
    label: str
    definition: str | None
    pref_labels: list[str] = field(default_factory=list)
    alt_labels: list[str] = field(default_factory=list)
    status: GlossaryStatus = GlossaryStatus.PROPOSED
    steward: str | None = None
    note: str | None = None
    updated_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "iri": self.iri,
            "kind": self.kind,
            "ontologySlug": self.ontology_slug,
            "label": self.label,
            "definition": self.definition,
            "prefLabels": list(self.pref_labels),
            "altLabels": list(self.alt_labels),
            "status": self.status.value,
            "steward": self.steward,
            "note": self.note,
            "updatedAt": self.updated_at,
        }
