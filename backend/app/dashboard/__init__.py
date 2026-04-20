"""Executive dashboard — aggregates workspace KPIs across projects.

A single endpoint returns one-screen health: project count, ontology
counts (hub/spoke), individuals, glossary coverage (approved /
proposed / deprecated), binding status (last ingest freshness),
alignment funnel (suggested → accepted), and the most recent
activities.
"""

from app.dashboard.service import DashboardService, DashboardSummary

__all__ = ["DashboardService", "DashboardSummary"]
