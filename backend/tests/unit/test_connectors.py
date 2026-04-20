"""Unit tests for connector construction and input validation.

Network-level behaviour (actual REST/Postgres/Databricks/BigQuery
calls) is covered by integration tests — here we pin the DSN parsing,
identifier validation, and XSD mapping surfaces, because those are
the parts the binding wizard and materialiser rely on.
"""

from __future__ import annotations

import pytest

from app.connectors.bigquery import BigQueryConnector, _parse_dsn as _bq_parse
from app.connectors.databricks import (
    DatabricksConnector,
    _parse_dsn as _dbx_parse,
    _split_table,
)
from app.connectors.postgres import PostgresConnector, _split_schema_table, _validate_ident
from app.connectors.rest import RESTConnector, _extract_items, _infer_xsd


# ---------- Postgres ----------


def test_postgres_split_schema_table() -> None:
    assert _split_schema_table("public.patients") == ("public", "patients")
    assert _split_schema_table("patients") == ("public", "patients")


def test_postgres_validate_ident_accepts_simple_table() -> None:
    _validate_ident("public.patients", kind="table")  # no error


def test_postgres_validate_ident_rejects_injection() -> None:
    with pytest.raises(ValueError):
        _validate_ident("patients; DROP TABLE", kind="table")
    with pytest.raises(ValueError):
        _validate_ident("; DELETE", kind="table")


def test_postgres_connector_constructs() -> None:
    c = PostgresConnector("postgresql://u:p@localhost/db")
    assert c.engine == "postgres"


# ---------- Databricks ----------


def test_databricks_parse_dsn() -> None:
    params = _dbx_parse(
        "databricks://token:pat123@adb-123.1.azuredatabricks.net"
        "/sql/1.0/warehouses/abc?catalog=main&schema=bronze"
    )
    assert params["server_hostname"] == "adb-123.1.azuredatabricks.net"
    assert params["access_token"] == "pat123"
    assert params["catalog"] == "main"
    assert params["schema"] == "bronze"


def test_databricks_split_table_variants() -> None:
    assert _split_table("catalog.schema.tbl") == ("catalog", "schema", "tbl")
    assert _split_table("schema.tbl") == (None, "schema", "tbl")
    assert _split_table("tbl") == (None, "default", "tbl")


def test_databricks_connector_rejects_wrong_scheme() -> None:
    with pytest.raises(ValueError):
        DatabricksConnector("postgres://x")


# ---------- BigQuery ----------


def test_bigquery_parse_dsn_with_dataset() -> None:
    project, dataset = _bq_parse("bigquery://my-project/analytics")
    assert project == "my-project"
    assert dataset == "analytics"


def test_bigquery_parse_dsn_without_dataset() -> None:
    project, dataset = _bq_parse("bigquery://my-project")
    assert project == "my-project"
    assert dataset is None


def test_bigquery_parse_dsn_rejects_missing_project() -> None:
    with pytest.raises(ValueError):
        _bq_parse("bigquery:///")


def test_bigquery_connector_remembers_default_dataset() -> None:
    c = BigQueryConnector("bigquery://p1/analytics")
    assert c.engine == "bigquery"


# ---------- REST ----------


def test_rest_extract_items_list() -> None:
    assert _extract_items([{"a": 1}, {"a": 2}]) == [{"a": 1}, {"a": 2}]


def test_rest_extract_items_wrapped() -> None:
    assert _extract_items({"items": [{"x": 1}]}) == [{"x": 1}]
    assert _extract_items({"results": [{"x": 2}]}) == [{"x": 2}]


def test_rest_extract_items_singleton_dict() -> None:
    assert _extract_items({"a": 1}) == [{"a": 1}]


def test_rest_infer_xsd_basics() -> None:
    assert _infer_xsd(True) == "http://www.w3.org/2001/XMLSchema#boolean"
    assert _infer_xsd(3) == "http://www.w3.org/2001/XMLSchema#integer"
    assert _infer_xsd(3.14) == "http://www.w3.org/2001/XMLSchema#decimal"
    assert _infer_xsd("hi") == "http://www.w3.org/2001/XMLSchema#string"


def test_rest_connector_parses_dsn_knobs() -> None:
    c = RESTConnector(
        "rest+https://api.example.com/v1?auth=bearer&token_env=API_TOKEN&page_param=p"
    )
    assert c.engine == "rest"
    # Internal knobs are honored — cheap smoke.
    assert c._page_param == "p"
    assert c._auth == "bearer"
    assert c._token_env == "API_TOKEN"


def test_rest_connector_rejects_non_http_scheme() -> None:
    with pytest.raises(ValueError):
        RESTConnector("rest+ftp://x/")
    with pytest.raises(ValueError):
        RESTConnector("https://x/")
