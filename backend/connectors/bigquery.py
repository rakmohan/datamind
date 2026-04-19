"""
BigQuery connector.

THREE_LEVEL hierarchy: project → dataset (schema) → table → field.

Authentication:
  - GOOGLE_APPLICATION_CREDENTIALS env var (standard ADC), or
  - explicit service account file via config (BQ_CREDENTIALS_FILE).

The connector wraps the synchronous google-cloud-bigquery SDK in
asyncio.to_thread() to keep the interface fully async without adding
a separate thread pool.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

# google-cloud-bigquery is optional at import time — only required when
# BigQueryConnector is actually instantiated. This allows the module to load
# on machines where the SDK is not installed (e.g. local dev against PostgreSQL only).
try:
    from google.cloud import bigquery as _bigquery_module
    from google.cloud.bigquery import Client as _BQClient
    from google.oauth2 import service_account as _service_account
    _HAS_BIGQUERY = True
except ImportError:  # pragma: no cover
    _HAS_BIGQUERY = False

from connectors.base import DatabaseConnector
from connectors.types import (
    FieldMeta,
    HierarchyType,
    TableMeta,
    TableSchema,
    TableStats,
)
from logger import get_logger

logger = get_logger(__name__)

# BigQuery mode → storage type string
_BQ_TYPE_MAP: dict[str, str] = {  # type: ignore[assignment]
    "STRING":    "STRING",
    "BYTES":     "BYTES",
    "INTEGER":   "INT64",
    "INT64":     "INT64",
    "FLOAT":     "FLOAT64",
    "FLOAT64":   "FLOAT64",
    "NUMERIC":   "NUMERIC",
    "BIGNUMERIC":"BIGNUMERIC",
    "BOOLEAN":   "BOOL",
    "BOOL":      "BOOL",
    "RECORD":    "STRUCT",
    "STRUCT":    "STRUCT",
    "TIMESTAMP": "TIMESTAMP",
    "DATE":      "DATE",
    "TIME":      "TIME",
    "DATETIME":  "DATETIME",
    "GEOGRAPHY": "GEOGRAPHY",
    "JSON":      "JSON",
}


def _to_storage_type(field: Any) -> str:
    """Convert a BQ SchemaField to a normalised storage type string."""
    base = _BQ_TYPE_MAP.get(field.field_type, field.field_type)
    if field.mode == "REPEATED":
        return f"ARRAY<{base}>"
    return base


def _epoch_ms_to_dt(epoch_ms: float | None) -> datetime | None:
    if epoch_ms is None:
        return None
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=timezone.utc)


class BigQueryConnector(DatabaseConnector):
    """
    Connector for Google BigQuery.

    Args:
        project_id:       GCP project ID.
        credentials_file: Path to a service account JSON file.
                          If None, uses Application Default Credentials (ADC).
        location:         BigQuery location hint, e.g. "US" or "EU".
    """

    hierarchy: HierarchyType = HierarchyType.THREE_LEVEL

    def __init__(
        self,
        project_id: str,
        credentials_file: str | None = None,
        location: str = "US",
    ) -> None:
        if not _HAS_BIGQUERY:
            raise ImportError(
                "google-cloud-bigquery is required for BigQueryConnector. "
                "Install it with: pip install google-cloud-bigquery google-cloud-bigquery-storage"
            )
        self._project_id = project_id
        self._location = location
        self._client: Any | None = None
        self._credentials_file = credentials_file

    # ── Client ────────────────────────────────────────────────────────────────

    def _get_client(self) -> Any:
        """Lazily initialise the BigQuery client (thread-safe enough for single-process use)."""
        if self._client is None:
            if self._credentials_file:
                credentials = _service_account.Credentials.from_service_account_file(
                    self._credentials_file,
                    scopes=["https://www.googleapis.com/auth/cloud-platform"],
                )
                self._client = _BQClient(
                    project=self._project_id,
                    credentials=credentials,
                    location=self._location,
                )
            else:
                self._client = _BQClient(
                    project=self._project_id,
                    location=self._location,
                )
            logger.info(
                "bigquery client initialised",
                project=self._project_id,
                location=self._location,
            )
        return self._client

    # ── Schema discovery ──────────────────────────────────────────────────────

    async def list_schemas(self) -> list[str]:
        """Return all dataset IDs in the project."""
        def _sync() -> list[str]:
            client = self._get_client()
            return [ds.dataset_id for ds in client.list_datasets()]

        schemas = await asyncio.to_thread(_sync)
        logger.debug("bigquery list_schemas", project=self._project_id, count=len(schemas))
        return schemas

    async def list_tables(self, schema: str) -> list[TableMeta]:
        """Return all tables in a dataset (schema)."""
        def _sync() -> list[TableMeta]:
            client = self._get_client()
            dataset_ref = _bigquery_module.DatasetReference(self._project_id, schema)
            tables = []
            for t in client.list_tables(dataset_ref):
                # list_tables() returns ListedTable — full metadata needs get_table()
                tables.append(
                    TableMeta(
                        schema=schema,
                        name=t.table_id,
                        # description and timestamps need a full get_table() call;
                        # defer to describe_table() to avoid N+1 on large datasets
                    )
                )
            return tables

        result = await asyncio.to_thread(_sync)
        logger.debug("bigquery list_tables", schema=schema, count=len(result))
        return result

    async def describe_table(self, schema: str, table: str) -> TableSchema:
        """
        Return full field-level schema including tech_definition from BQ column
        descriptions and table-level description.
        """
        def _sync() -> TableSchema:
            client = self._get_client()
            table_ref = _bigquery_module.TableReference(
                _bigquery_module.DatasetReference(self._project_id, schema),
                table,
            )
            bq_table = client.get_table(table_ref)

            fields = []
            for i, col in enumerate(bq_table.schema):
                fields.append(
                    FieldMeta(
                        name=col.name,
                        storage_type=_to_storage_type(col),
                        is_nullable=(col.mode != "REQUIRED"),
                        ordinal_position=i,
                        tech_definition=col.description or None,
                    )
                )

            return TableSchema(
                database=self._project_id,
                schema=schema,
                name=table,
                fields=fields,
                description=bq_table.description or None,
            )

        result = await asyncio.to_thread(_sync)
        logger.debug(
            "bigquery describe_table",
            schema=schema,
            table=table,
            field_count=len(result.fields),
        )
        return result

    # ── Data sampling ─────────────────────────────────────────────────────────

    async def sample_field(
        self,
        schema: str,
        table: str,
        field: str,
        n: int = 100,
    ) -> list[Any]:
        """
        Return up to `n` non-null distinct values from a field via a SQL query.
        Uses TABLESAMPLE SYSTEM (1 PERCENT) on large tables to keep cost low.
        """
        def _sync() -> list[Any]:
            client = self._get_client()
            fqn = f"`{self._project_id}.{schema}.{table}`"
            query = (
                f"SELECT DISTINCT `{field}` "
                f"FROM {fqn} "
                f"TABLESAMPLE SYSTEM (1 PERCENT) "
                f"WHERE `{field}` IS NOT NULL "
                f"LIMIT {n}"
            )
            rows = list(client.query(query).result())
            return [row[field] for row in rows]

        result = await asyncio.to_thread(_sync)
        logger.debug(
            "bigquery sample_field",
            schema=schema,
            table=table,
            field=field,
            sample_count=len(result),
        )
        return result

    # ── Statistics ────────────────────────────────────────────────────────────

    async def get_table_stats(self, schema: str, table: str) -> TableStats:
        """
        Return row count, null counts per field, and last modified timestamp.
        Uses INFORMATION_SCHEMA.TABLES + a COUNT(*) query.
        """
        def _sync() -> TableStats:
            client = self._get_client()

            # --- row count + last modified from INFORMATION_SCHEMA ---
            meta_query = f"""
                SELECT
                    row_count,
                    TIMESTAMP_MILLIS(last_modified_time) AS last_modified
                FROM `{self._project_id}.{schema}.__TABLES__`
                WHERE table_id = '{table}'
            """
            meta_rows = list(client.query(meta_query).result())
            row_count = None
            last_modified = None
            if meta_rows:
                row_count = meta_rows[0]["row_count"]
                last_modified = meta_rows[0]["last_modified"]

            # --- null counts per column ---
            table_ref = _bigquery_module.TableReference(
                _bigquery_module.DatasetReference(self._project_id, schema),
                table,
            )
            bq_table = client.get_table(table_ref)
            col_names = [
                f.name for f in bq_table.schema
                if f.field_type not in ("RECORD", "STRUCT")  # skip nested
            ]

            null_counts: dict[str, int] = {}
            if col_names and row_count:
                null_exprs = ", ".join(
                    f"COUNTIF(`{c}` IS NULL) AS `{c}`" for c in col_names
                )
                null_query = (
                    f"SELECT {null_exprs} "
                    f"FROM `{self._project_id}.{schema}.{table}`"
                )
                null_row = list(client.query(null_query).result())
                if null_row:
                    null_counts = dict(null_row[0])

            return TableStats(
                database=self._project_id,
                schema=schema,
                name=table,
                row_count=row_count,
                null_counts=null_counts,
                last_modified=last_modified,
                partition_field=bq_table.time_partitioning.field
                if bq_table.time_partitioning
                else None,
            )

        result = await asyncio.to_thread(_sync)
        logger.debug(
            "bigquery get_table_stats",
            schema=schema,
            table=table,
            row_count=result.row_count,
        )
        return result

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def close(self) -> None:
        if self._client is not None:
            await asyncio.to_thread(self._client.close)
            self._client = None
            logger.info("bigquery client closed", project=self._project_id)
