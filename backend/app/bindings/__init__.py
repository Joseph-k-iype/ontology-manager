"""Physical-data binding layer: maps ontology classes to real tables.

A binding tells the platform how instances of a class live in the outside
world. Three modes are supported (see `BindingMode`); v1 ships materialize,
virtual, and hybrid, with the connector implementations choosing what to
honour.
"""

from app.bindings.models import (
    Binding,
    BindingMode,
    IngestRun,
    IngestStatus,
    PredicateSpec,
)
from app.bindings.repo import BindingRepo
from app.bindings.service import BindingService

__all__ = [
    "Binding",
    "BindingMode",
    "IngestRun",
    "IngestStatus",
    "PredicateSpec",
    "BindingRepo",
    "BindingService",
]
