"""
Abstract base class for all database connectors.

Each connector implements this interface. The rest of the system
(services, agents, API routes) depends only on this ABC — never on
concrete connector classes directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from connectors.types import (
    FieldMeta,
    HierarchyType,
    TableMeta,
    TableSchema,
    TableStats,
)


class DatabaseConnector(ABC):
    """
    Stateless connector to a source database.

    Connection pooling is handled externally (at the service layer) —
    connector instances may be created per-request or reused; they must
    not store mutable connection state.

    Subclasses must:
      1. Set class-level `hierarchy` (defaults to THREE_LEVEL).
      2. Implement all abstract methods.
      3. Register themselves in ConnectorRegistry.
    """

    hierarchy: HierarchyType = HierarchyType.THREE_LEVEL

    # ── Schema discovery ──────────────────────────────────────────────────────

    @abstractmethod
    async def list_schemas(self) -> list[str]:
        """
        Return all schema names visible to this connector.

        For THREE_LEVEL databases: returns actual schemas/datasets.
        For TWO_LEVEL databases:   returns [database_name] (virtual schema).
        """
        ...

    @abstractmethod
    async def list_tables(self, schema: str) -> list[TableMeta]:
        """
        Return metadata for all tables in the given schema.

        For TWO_LEVEL databases the schema parameter is the database name
        (the virtual schema returned by list_schemas()) and is effectively
        ignored — all tables in the database are returned.
        """
        ...

    @abstractmethod
    async def describe_table(self, schema: str, table: str) -> TableSchema:
        """
        Return full schema for a table: all fields with type, nullability,
        ordinal position, and tech_definition (from INFORMATION_SCHEMA if
        available, else None).
        """
        ...

    # ── Data sampling ─────────────────────────────────────────────────────────

    @abstractmethod
    async def sample_field(
        self,
        schema: str,
        table: str,
        field: str,
        n: int = 100,
    ) -> list[Any]:
        """
        Return up to `n` non-null sample values from a field.
        Used by SampleClassifier for semantic type inference.
        """
        ...

    # ── Statistics ────────────────────────────────────────────────────────────

    @abstractmethod
    async def get_table_stats(self, schema: str, table: str) -> TableStats:
        """
        Return table-level statistics: row count, null counts per field,
        distinct counts per field, last modified timestamp.
        """
        ...

    # ── Lifecycle ────────────────────────────────────────────────────────────

    async def close(self) -> None:
        """
        Release any resources held by this connector (connections, pools).
        Default no-op — override if cleanup is needed.
        """
