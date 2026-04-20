"""High-level binding service.

Wraps the repo + materializer, handles validation, fetches the right
connector for a DataSource, and records PROV-O activities for every
mutation. The API router stays thin and project-role-gated via
`require_project_role(ProjectRole.ARCHITECT)` on mutation endpoints.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from app.bindings.materializer import BindingMaterializer, MaterializeResult
from app.bindings.models import (
    Binding,
    BindingMode,
    IngestRun,
    IngestStatus,
    PredicateSpec,
)
from app.bindings.repo import BindingRepo
from app.connectors.base import Connector
from app.connectors.bigquery import BigQueryConnector
from app.connectors.csv_connector import CSVConnector
from app.connectors.databricks import DatabricksConnector
from app.connectors.postgres import PostgresConnector
from app.connectors.rest import RESTConnector
from app.falkor.client import FalkorClient
from app.projects.service import ProjectService

log = logging.getLogger(__name__)


class BindingService:
    def __init__(
        self,
        *,
        repo: BindingRepo,
        falkor: FalkorClient,
        project_service: ProjectService,
        secret_resolver: "SecretResolver | None" = None,
    ) -> None:
        self._repo = repo
        self._falkor = falkor
        self._projects = project_service
        self._secrets = secret_resolver or EnvSecretResolver()

    # ---------- binding lifecycle ----------

    async def create_binding(
        self,
        *,
        project_id: int,
        ontology_slug: str,
        class_iri: str,
        datasource_id: int,
        mode: BindingMode,
        table: str,
        pk_column: str,
        label_column: str | None,
        iri_template: str,
        predicates: list[PredicateSpec],
        refresh_cron: str | None = None,
        actor: str = "system",
    ) -> Binding:
        if not table or not pk_column or not iri_template:
            raise ValueError("table, pk_column and iri_template are required")
        if "{" not in iri_template or "}" not in iri_template:
            raise ValueError("iri_template must contain at least one {column} placeholder")
        # Sanity-check the referenced datasource exists in this project's chain.
        await self._projects.get_datasource_for_project(
            project_id=project_id, datasource_id=datasource_id
        )
        binding = await self._repo.create_binding(
            project_id=project_id,
            ontology_slug=ontology_slug,
            class_iri=class_iri,
            datasource_id=datasource_id,
            mode=mode,
            table=table,
            pk_column=pk_column,
            label_column=label_column,
            iri_template=iri_template,
            predicates=list(predicates),
            refresh_cron=refresh_cron,
        )
        await self._projects.record_activity(
            type_="binding.create",
            project_id=project_id,
            datasource_id=datasource_id,
            actor=actor,
            payload={
                "bindingId": binding.id,
                "classIri": class_iri,
                "mode": mode.value,
                "table": table,
            },
        )
        return binding

    async def delete_binding(self, binding_id: int, *, actor: str = "system") -> None:
        binding = await self._repo.get_binding(binding_id)
        if binding is None:
            return
        await self._repo.delete_binding(binding_id)
        await self._projects.record_activity(
            type_="binding.delete",
            project_id=binding.project_id,
            datasource_id=binding.datasource_id,
            actor=actor,
            payload={"bindingId": binding_id},
        )

    async def list_bindings(
        self, *, project_id: int | None = None, class_iri: str | None = None
    ) -> list[Binding]:
        return await self._repo.list_bindings(
            project_id=project_id, class_iri=class_iri
        )

    async def get_binding(self, binding_id: int) -> Binding | None:
        return await self._repo.get_binding(binding_id)

    # ---------- materialisation ----------

    async def run_ingest(
        self,
        binding_id: int,
        *,
        graph_key: str,
        actor: str = "system",
        max_rows: int | None = None,
        connector: Connector | None = None,
    ) -> IngestRun:
        """Execute one materialisation pass and return the audit record.

        `connector` can be injected by tests or callers that want to
        re-use a pooled client. When omitted, the service resolves the
        datasource and builds a connector from scratch.
        """

        binding = await self._repo.get_binding(binding_id)
        if binding is None:
            raise LookupError(f"binding {binding_id} not found")

        run = await self._repo.start_run(binding_id)
        owns_connector = connector is None
        try:
            if connector is None:
                connector = await self._resolve_connector(binding.datasource_id)
            materializer = BindingMaterializer(self._falkor)
            result: MaterializeResult = await materializer.run(
                binding, connector, graph_key, max_rows=max_rows
            )
        except Exception as exc:
            finished = await self._repo.finish_run(
                run.id,
                rows_seen=0,
                rows_upserted=0,
                status=IngestStatus.FAILED,
                error=f"{type(exc).__name__}: {exc}",
            )
            await self._projects.record_activity(
                type_="binding.ingest.failed",
                project_id=binding.project_id,
                datasource_id=binding.datasource_id,
                actor=actor,
                payload={"bindingId": binding_id, "error": finished.error},
            )
            return finished
        finally:
            if owns_connector and connector is not None:
                close = getattr(connector, "close", None)
                if close is not None:
                    try:
                        await close()
                    except Exception:  # pragma: no cover - best effort
                        pass

        finished = await self._repo.finish_run(
            run.id,
            rows_seen=result.rows_seen,
            rows_upserted=result.rows_upserted,
            status=result.status,
            error=result.error,
        )
        await self._projects.record_activity(
            type_="binding.ingest",
            project_id=binding.project_id,
            datasource_id=binding.datasource_id,
            actor=actor,
            payload={
                "bindingId": binding_id,
                "rowsSeen": result.rows_seen,
                "rowsUpserted": result.rows_upserted,
                "status": result.status.value,
            },
        )
        return finished

    async def list_runs(self, *, binding_id: int, limit: int = 20) -> list[IngestRun]:
        return await self._repo.list_runs(binding_id=binding_id, limit=limit)

    # ---------- connector resolution ----------

    async def _resolve_connector(self, datasource_id: int) -> Connector:
        """Build a connector for the datasource's engine.

        The engine name is read from the `databases` row (not the
        datasource) so a single datasource could be re-pointed at a
        different database without losing bindings.
        """

        ds = await self._projects.get_datasource(datasource_id)
        db = await self._projects.get_database(ds.database_id)
        engine = db.engine
        dsn = self._secrets.resolve(
            secret_ref=ds.conn_uri_secret_ref, env_var=ds.secret_env_var
        )
        if engine == "csv":
            return CSVConnector(dsn)
        if engine == "postgres":
            return PostgresConnector(dsn)
        if engine == "databricks":
            return DatabricksConnector(dsn)
        if engine == "bigquery":
            return BigQueryConnector(dsn)
        if engine == "rest":
            return RESTConnector(dsn)
        raise ValueError(f"unsupported engine for binding: {engine}")


class SecretResolver:
    """Protocol-ish: resolve a secret ref or env var to a connection string."""

    def resolve(
        self, *, secret_ref: str | None, env_var: str | None
    ) -> str:  # pragma: no cover
        raise NotImplementedError


class EnvSecretResolver(SecretResolver):
    """v1 default: read connection strings from env vars.

    `secret_ref` lets CI pass a file path (for CSV uploads) directly;
    otherwise we read the named env var. Secrets never live in SQLite.
    """

    def resolve(self, *, secret_ref: str | None, env_var: str | None) -> str:
        if secret_ref:
            if Path(secret_ref).exists() or secret_ref.startswith("/"):
                return secret_ref
            return secret_ref
        if env_var:
            import os

            value = os.environ.get(env_var)
            if not value:
                raise LookupError(
                    f"env var {env_var!r} referenced by datasource is not set"
                )
            return value
        raise LookupError("datasource has neither secret_ref nor secret_env_var")
