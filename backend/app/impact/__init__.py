"""Change-impact analysis.

Before a steward deprecates or deletes a class, we count every place
that depends on it: subclasses, instances (individuals), property
domains/ranges that reference it, bindings that project rows into it,
and alignments that touch it. The report is advisory — nothing is
blocked automatically — but it gives the steward something concrete
to consult before destructive edits.
"""

from app.impact.service import ImpactReport, ImpactService

__all__ = ["ImpactReport", "ImpactService"]
