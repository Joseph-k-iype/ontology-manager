"""Data lineage: trace an :Individual back to the source rows + bindings.

Lineage is a *derived view* — there's no new storage. The service stitches
together: the ingest_runs table (when + what was materialised), the
class_bindings table (which datasource + table), and PROV-O Activity
nodes in the `prov` graph (who triggered it, with what role).
"""

from app.lineage.service import LineageNode, LineageReport, LineageService

__all__ = ["LineageNode", "LineageReport", "LineageService"]
