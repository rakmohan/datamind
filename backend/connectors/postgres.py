"""
PostgreSQL connector (target database to scan — NOT the catalog store).

THREE_LEVEL hierarchy: database → schema → table → field.

Uses psycopg2 (sync) wrapped in asyncio.to_thread(), consistent with
BigQueryConnector so the entire connector layer shares the same pattern.
The catalog store (PostgreSQL) uses asyncpg via SQLAlchemy and is
managed separately in catalog/store.py.

Reads field descriptions from:
  - pg_catalog.col_description() — set via COMMENT ON COLUMN ...
  - information_schema.columns.column_comment (PostgreSQL 16+, via pg_description)
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Generator

import psycopg2
import psycopg2.extras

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


@contextmanager
def _cursor(dsn: str) -> Generator[psycopg2.extensions.cursor, None, None]:
    """Open a short-lived connection for a single query block."""
    conn = psycopg2.connect(dsn, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        with conn.cursor() as cur:
            yield cur
    finally:
        conn.close()


class PostgresConnector(DatabaseConnector):
    """
    Connector for a target PostgreSQL database.

    Args:
        dsn:          libpq DSN string, e.g.
                      "postgresql://user:pass@host:5432/mydb"
        connector_id: Human-readable identifier (used for logging only).
    """

    hierarchy: HierarchyType = HierarchyType.THREE_LEVEL

    def __init__(self, dsn: str, connector_id: str = "postgres") -> None:
        self._dsn = dsn
        self._connector_id = connector_id

    # ── Schema discovery ──────────────────────────────────────────────────────

    async def list_schemas(self) -> list[str]:
        """
        Return all non-system schemas (excludes information_schema, pg_catalog, etc.).
        """
        def _sync() -> list[str]:
            with _cursor(self._dsn) as cur:
                cur.execute(
                    """
                    SELECT schema_name
                    FROM information_schema.schemata
                    WHERE schema_name NOT IN (
                        'information_schema', 'pg_catalog',
                        'pg_toast', 'pg_temp_1', 'pg_toast_temp_1'
                    )
                    AND schema_name NOT LIKE 'pg_%'
                    ORDER BY schema_name
                    """
                )
                return [row["schema_name"] for row in cur.fetchall()]

        result = await asyncio.to_thread(_sync)
        logger.debug("postgres list_schemas", connector=self._connector_id, count=len(result))
        return result

    async def list_tables(self, schema: str) -> list[TableMeta]:
        """Return BASE TABLE and VIEW entries in the given schema."""
        def _sync() -> list[TableMeta]:
            with _cursor(self._dsn) as cur:
                cur.execute(
                    """
                    SELECT
                        t.table_name,
                        obj_description(
                            (quote_ident(t.table_schema) || '.' || quote_ident(t.table_name))::regclass,
                            'pg_class'
                        ) AS description
                    FROM information_schema.tables t
                    WHERE t.table_schema = %s
                      AND t.table_type IN ('BASE TABLE', 'VIEW')
                    ORDER BY t.table_name
                    """,
                    (schema,),
                )
                return [
                    TableMeta(
                        schema=schema,
                        name=row["table_name"],
                        description=row["description"],
                    )
                    for row in cur.fetchall()
                ]

        result = await asyncio.to_thread(_sync)
        logger.debug("postgres list_tables", schema=schema, count=len(result))
        return result

    async def describe_table(self, schema: str, table: str) -> TableSchema:
        """
        Return full field schema with storage types, nullability, ordinal position,
        and tech_definition sourced from pg_catalog column comments.
        """
        def _sync() -> TableSchema:
            with _cursor(self._dsn) as cur:
                # Table description
                cur.execute(
                    """
                    SELECT obj_description(
                        (quote_ident(%s) || '.' || quote_ident(%s))::regclass,
                        'pg_class'
                    ) AS description
                    """,
                    (schema, table),
                )
                table_row = cur.fetchone()
                table_desc = table_row["description"] if table_row else None

                # Column metadata + descriptions from pg_catalog
                cur.execute(
                    """
                    SELECT
                        c.column_name,
                        c.data_type,
                        c.character_maximum_length,
                        c.numeric_precision,
                        c.numeric_scale,
                        c.is_nullable,
                        c.ordinal_position,
                        c.column_default,
                        pg_catalog.col_description(
                            (quote_ident(c.table_schema) || '.' || quote_ident(c.table_name))::regclass,
                            c.ordinal_position
                        ) AS tech_definition
                    FROM information_schema.columns c
                    WHERE c.table_schema = %s
                      AND c.table_name  = %s
                    ORDER BY c.ordinal_position
                    """,
                    (schema, table),
                )
                rows = cur.fetchall()

                # Primary key columns
                cur.execute(
                    """
                    SELECT kcu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON kcu.constraint_name = tc.constraint_name
                     AND kcu.table_schema    = tc.table_schema
                    WHERE tc.table_schema    = %s
                      AND tc.table_name      = %s
                      AND tc.constraint_type = 'PRIMARY KEY'
                    """,
                    (schema, table),
                )
                pk_cols = {row["column_name"] for row in cur.fetchall()}

                # Foreign key columns
                cur.execute(
                    """
                    SELECT kcu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON kcu.constraint_name = tc.constraint_name
                     AND kcu.table_schema    = tc.table_schema
                    WHERE tc.table_schema    = %s
                      AND tc.table_name      = %s
                      AND tc.constraint_type = 'FOREIGN KEY'
                    """,
                    (schema, table),
                )
                fk_cols = {row["column_name"] for row in cur.fetchall()}

            fields = [
                FieldMeta(
                    name=row["column_name"],
                    storage_type=_pg_storage_type(row),
                    is_nullable=(row["is_nullable"] == "YES"),
                    ordinal_position=row["ordinal_position"],
                    tech_definition=row["tech_definition"],
                    default_value=row["column_default"],
                    is_primary_key=row["column_name"] in pk_cols,
                    is_foreign_key=row["column_name"] in fk_cols,
                )
                for row in rows
            ]

            return TableSchema(
                database=_db_name_from_dsn(self._dsn),
                schema=schema,
                name=table,
                fields=fields,
                description=table_desc,
            )

        result = await asyncio.to_thread(_sync)
        logger.debug(
            "postgres describe_table",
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
        """Return up to `n` distinct non-null values from a column via TABLESAMPLE."""
        def _sync() -> list[Any]:
            with _cursor(self._dsn) as cur:
                # TABLESAMPLE BERNOULLI is row-level; use system for speed on large tables.
                # Fall back to a regular LIMIT if TABLESAMPLE yields too few rows.
                cur.execute(
                    f"""
                    SELECT DISTINCT {psycopg2.extensions.quote_ident(field, cur)}
                    FROM {psycopg2.extensions.quote_ident(schema, cur)}.{psycopg2.extensions.quote_ident(table, cur)}
                    TABLESAMPLE SYSTEM (1)
                    WHERE {psycopg2.extensions.quote_ident(field, cur)} IS NOT NULL
                    LIMIT %s
                    """,
                    (n,),
                )
                rows = cur.fetchall()
                if len(rows) < min(n, 10):
                    # table too small for 1% sample — retry without TABLESAMPLE
                    cur.execute(
                        f"""
                        SELECT DISTINCT {psycopg2.extensions.quote_ident(field, cur)}
                        FROM {psycopg2.extensions.quote_ident(schema, cur)}.{psycopg2.extensions.quote_ident(table, cur)}
                        WHERE {psycopg2.extensions.quote_ident(field, cur)} IS NOT NULL
                        LIMIT %s
                        """,
                        (n,),
                    )
                    rows = cur.fetchall()
                return [row[field] for row in rows]

        result = await asyncio.to_thread(_sync)
        logger.debug(
            "postgres sample_field",
            schema=schema,
            table=table,
            field=field,
            sample_count=len(result),
        )
        return result

    # ── Statistics ────────────────────────────────────────────────────────────

    async def get_table_stats(self, schema: str, table: str) -> TableStats:
        """
        Return row count (from pg_stat_user_tables for speed), null counts,
        distinct counts, and last autovacuum/analyze timestamp as a proxy
        for last_modified.
        """
        def _sync() -> TableStats:
            with _cursor(self._dsn) as cur:
                # Row count estimate from pg_class (fast, may be approximate)
                cur.execute(
                    """
                    SELECT reltuples::BIGINT AS row_count
                    FROM pg_class
                    WHERE oid = (
                        quote_ident(%s) || '.' || quote_ident(%s)
                    )::regclass
                    """,
                    (schema, table),
                )
                rc_row = cur.fetchone()
                row_count = int(rc_row["row_count"]) if rc_row and rc_row["row_count"] >= 0 else None

                # Last analyze timestamp as a freshness proxy
                cur.execute(
                    """
                    SELECT last_autoanalyze, last_analyze
                    FROM pg_stat_user_tables
                    WHERE schemaname = %s AND relname = %s
                    """,
                    (schema, table),
                )
                stat_row = cur.fetchone()
                last_modified: datetime | None = None
                if stat_row:
                    last_modified = stat_row["last_autoanalyze"] or stat_row["last_analyze"]

                # Column names for null + distinct counts
                cur.execute(
                    """
                    SELECT column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = %s AND table_name = %s
                    ORDER BY ordinal_position
                    """,
                    (schema, table),
                )
                cols = [
                    row["column_name"]
                    for row in cur.fetchall()
                    if row["data_type"] not in ("USER-DEFINED", "ARRAY")
                ]

                null_counts: dict[str, int] = {}
                distinct_counts: dict[str, int] = {}

                if cols and row_count:
                    null_exprs = ", ".join(
                        f"COUNT(*) FILTER (WHERE {psycopg2.extensions.quote_ident(c, cur)} IS NULL) AS null_{i}"
                        for i, c in enumerate(cols)
                    )
                    distinct_exprs = ", ".join(
                        f"COUNT(DISTINCT {psycopg2.extensions.quote_ident(c, cur)}) AS dist_{i}"
                        for i, c in enumerate(cols)
                    )
                    cur.execute(
                        f"SELECT {null_exprs}, {distinct_exprs} "
                        f"FROM {psycopg2.extensions.quote_ident(schema, cur)}.{psycopg2.extensions.quote_ident(table, cur)}"
                    )
                    stat = cur.fetchone()
                    if stat:
                        for i, c in enumerate(cols):
                            null_counts[c] = stat[f"null_{i}"]
                            distinct_counts[c] = stat[f"dist_{i}"]

                return TableStats(
                    database=_db_name_from_dsn(self._dsn),
                    schema=schema,
                    name=table,
                    row_count=row_count,
                    null_counts=null_counts,
                    distinct_counts=distinct_counts,
                    last_modified=last_modified,
                )

        result = await asyncio.to_thread(_sync)
        logger.debug(
            "postgres get_table_stats",
            schema=schema,
            table=table,
            row_count=result.row_count,
        )
        return result

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def close(self) -> None:
        """No persistent connection held — nothing to close."""
        logger.info("postgres connector closed", connector=self._connector_id)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _pg_storage_type(row: dict) -> str:
    """Build a human-readable storage type from information_schema.columns row."""
    dtype = row["data_type"]
    if dtype in ("character varying", "varchar"):
        ml = row.get("character_maximum_length")
        return f"VARCHAR({ml})" if ml else "VARCHAR"
    if dtype == "character":
        ml = row.get("character_maximum_length")
        return f"CHAR({ml})" if ml else "CHAR"
    if dtype == "numeric":
        p, s = row.get("numeric_precision"), row.get("numeric_scale")
        if p and s is not None:
            return f"NUMERIC({p},{s})"
    return dtype.upper()


def _db_name_from_dsn(dsn: str) -> str:
    """Extract the database name from a libpq DSN string (best-effort)."""
    # handles: postgresql://user:pass@host:5432/dbname
    try:
        return dsn.rsplit("/", 1)[-1].split("?")[0]
    except Exception:
        return "postgres"
