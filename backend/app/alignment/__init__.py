"""Hub↔spoke alignment: mapping store + suggester.

The suggester depends on the langgraph-backed rerank agent. Unit-test
environments without langgraph installed still need to import the
repo (the store), so we tolerate a missing dependency here and only
re-export the suggester when it can be loaded.
"""

from app.alignment.repo import (
    ALIGNMENT_GRAPH,
    Alignment,
    AlignmentRepo,
)

__all__ = [
    "ALIGNMENT_GRAPH",
    "Alignment",
    "AlignmentRepo",
]

try:  # pragma: no cover - optional dependency
    from app.alignment.suggester import AlignmentSuggester, SuggestionsForClass

    __all__ += ["AlignmentSuggester", "SuggestionsForClass"]
except ImportError:  # langgraph not installed — leave the suggester out
    pass
