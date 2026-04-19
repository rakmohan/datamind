"""
Shared data types for the connector layer.

All connectors return these types so the rest of the system
has a uniform schema regardless of the underlying database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class HierarchyType(str, Enum):
    """
    Describes how many levels a database uses above the table level.

    THREE_LEVEL — database → schema → table  (BigQuery, PostgreSQL, Snowflake)
    TWO_LEVEL   — database → table           (MySQL, SQLite)

    Two-level connectors expose a virtual schema equal to the database name
    so the rest of the system never needs to special-case hierarchy.
    """
    THREE_LEVEL = "three_level"
    TWO_LEVEL   = "two_level"


@dataclass
class TableMeta:
    """Lightweight table descriptor returned by list_tables()."""
    schema: str
    name: str
    description: str | None = None          # from INFORMATION_SCHEMA / BigQuery table description
    row_count: int | None = None
    created_at: datetime | None = None
    last_modified: datetime | None = None


@dataclass
class FieldMeta:
    """Full field descriptor returned by describe_table()."""
    name: str
    storage_type: str                       # raw DB type, e.g. "VARCHAR(255)", "INT64", "DATE"
    is_nullable: bool = True
    ordinal_position: int = 0
    tech_definition: str | None = None      # description from INFORMATION_SCHEMA (read-only)
    default_value: str | None = None
    is_primary_key: bool = False
    is_foreign_key: bool = False


@dataclass
class TableSchema:
    """Complete table schema returned by describe_table()."""
    database: str
    schema: str
    name: str
    fields: list[FieldMeta] = field(default_factory=list)
    description: str | None = None          # table-level tech description


@dataclass
class TableStats:
    """Table-level statistics returned by get_table_stats()."""
    database: str
    schema: str
    name: str
    row_count: int | None = None
    null_counts: dict[str, int] = field(default_factory=dict)   # field_name → null count
    distinct_counts: dict[str, int] = field(default_factory=dict)
    last_modified: datetime | None = None
    size_bytes: int | None = None
    partition_field: str | None = None      # BigQuery partitioning field, if any
    extra: dict[str, Any] = field(default_factory=dict)
