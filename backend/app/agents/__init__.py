"""LangGraph agents.

The langgraph-backed agents (`nl2cypher`, `alignment_rerank`) depend on
the `langgraph` package. Unit-test environments without `langgraph`
installed still need to import CSV→ontology (which is pure OpenAI, no
langgraph), so the package __init__ tolerates a missing import and
re-exports only what's importable.
"""

from app.agents.authoring_assistant import (
    AuthoringAssistantAgent,
    AuthoringChange,
    AuthoringProposal,
)
from app.agents.csv_to_ontology import (
    CSVProposal,
    CSVToOntologyAgent,
    PredicateProposal,
)

__all__ = [
    "AuthoringAssistantAgent",
    "AuthoringChange",
    "AuthoringProposal",
    "CSVProposal",
    "CSVToOntologyAgent",
    "PredicateProposal",
]

try:  # pragma: no cover - optional dependency
    from app.agents.alignment_rerank import (
        AlignmentRerankAgent,
        RerankCandidate,
        RerankResult,
    )
    from app.agents.nl2cypher import NL2CypherAgent, NL2CypherResult

    __all__ += [
        "AlignmentRerankAgent",
        "RerankCandidate",
        "RerankResult",
        "NL2CypherAgent",
        "NL2CypherResult",
    ]
except ImportError:  # langgraph not installed — leave the langgraph agents out
    pass
