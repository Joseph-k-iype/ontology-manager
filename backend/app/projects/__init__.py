"""Project / System / Database / DataSource scoping layer.

A Project is a business initiative that selects its own ontologies and
registers its own data sources. Many projects coexist in one workspace
without bleeding into each other. Ontology slugs stay globally unique
(hubs are legitimately shared); Project membership is a SQLite join
layer, not a FalkorDB graph-key layer.
"""

from app.projects.models import (
    Database,
    DataSource,
    Membership,
    Project,
    ProjectOntology,
    ProjectRole,
    System,
    Workspace,
)
from app.projects.service import ProjectService

__all__ = [
    "Database",
    "DataSource",
    "Membership",
    "Project",
    "ProjectOntology",
    "ProjectRole",
    "ProjectService",
    "System",
    "Workspace",
]
