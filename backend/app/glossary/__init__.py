"""Business glossary — projects every class + concept in the workspace as a
SKOS-shaped term, paired with a steward approval state stored in SQLite.

Terms are *derived* from the ontology graphs — we never mint a parallel
store. The SQLite side holds the lightweight workflow state: `proposed`
→ `approved` → `deprecated`, with an audit trail of who changed what.
"""

from app.glossary.models import (
    GlossaryStatus,
    GlossaryStatusRecord,
    GlossaryTerm,
)
from app.glossary.repo import GlossaryRepo
from app.glossary.service import GlossaryService

__all__ = [
    "GlossaryRepo",
    "GlossaryService",
    "GlossaryStatus",
    "GlossaryStatusRecord",
    "GlossaryTerm",
]
