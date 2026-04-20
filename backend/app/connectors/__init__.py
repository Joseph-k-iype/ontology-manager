"""Source connectors.

Each connector speaks a common `Connector` protocol so the binding
layer doesn't know whether rows come from Postgres, a CSV upload, a
Databricks table, or an OpenAPI endpoint. All connectors are optional
imports — the actual database drivers are loaded lazily inside each
concrete implementation so the project boots with none of them
installed.
"""

from app.connectors.base import ColumnInfo, Connector, SchemaInfo
from app.connectors.bigquery import BigQueryConnector
from app.connectors.csv_connector import CSVConnector
from app.connectors.databricks import DatabricksConnector
from app.connectors.postgres import PostgresConnector
from app.connectors.rest import RESTConnector

__all__ = [
    "ColumnInfo",
    "Connector",
    "SchemaInfo",
    "BigQueryConnector",
    "CSVConnector",
    "DatabricksConnector",
    "PostgresConnector",
    "RESTConnector",
]
