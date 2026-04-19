"""
CatalogStore abstract base class.

All agent nodes, services, and API routes write to the catalog
through this interface — never to concrete store implementations directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from catalog.models import (
    CatalogEvent,
    DatabaseEntry,
    FieldEntry,
    ReviewItem,
    SchemaDiff,
    SchemaEntry,
    SchemaSnapshot,
    TableEntry,
)


class CatalogStore(ABC):
    """
    Async CRUD interface for the DataMind catalog.

    All methods are async. Implementations manage their own
    sessions/transactions internally — callers do not handle sessions.
    """

    # ── Upsert (create-or-update) ─────────────────────────────────────────────

    @abstractmethod
    async def upsert_database(self, connector_id: str, name: str, db_type: str) -> DatabaseEntry:
        """Return existing or create new DatabaseEntry."""
        ...

    @abstractmethod
    async def upsert_schema(self, database_id: str, name: str | None) -> SchemaEntry:
        """Return existing or create new SchemaEntry under the given database."""
        ...

    @abstractmethod
    async def upsert_table(
        self,
        schema_id: str,
        name: str,
        description: str | None = None,
        row_count: int | None = None,
    ) -> TableEntry:
        ...

    @abstractmethod
    async def upsert_field(
        self,
        table_id: str,
        name: str,
        storage_type: str,
        ordinal_position: int = 0,
        is_nullable: bool = True,
        is_primary_key: bool = False,
        is_foreign_key: bool = False,
        tech_definition: str | None = None,
    ) -> FieldEntry:
        ...

    # ── Field enrichment updates ──────────────────────────────────────────────

    @abstractmethod
    async def update_field_classification(
        self,
        field_id: str,
        semantic_type: str | None,
        privacy_class: str | None,
        ip_class: str | None,
        pii: bool,
        pci: bool,
        phi: bool,
        confidence: float | None = None,
    ) -> FieldEntry:
        ...

    @abstractmethod
    async def update_field_definition(
        self,
        field_id: str,
        business_definition: str,
        definition_source: str,
        qdrant_indexed: bool = False,
    ) -> FieldEntry:
        ...

    @abstractmethod
    async def update_table_quality(
        self,
        table_id: str,
        quality_score: float,
        row_count: int | None = None,
        last_scanned_at: datetime | None = None,
    ) -> TableEntry:
        ...

    # ── Read ──────────────────────────────────────────────────────────────────

    @abstractmethod
    async def get_database(self, connector_id: str, name: str) -> DatabaseEntry | None:
        ...

    @abstractmethod
    async def list_databases(self) -> list[DatabaseEntry]:
        ...

    @abstractmethod
    async def list_schemas(self, database_id: str) -> list[SchemaEntry]:
        ...

    @abstractmethod
    async def list_tables(self, schema_id: str) -> list[TableEntry]:
        ...

    @abstractmethod
    async def list_fields(self, table_id: str) -> list[FieldEntry]:
        ...

    @abstractmethod
    async def get_field(self, field_id: str) -> FieldEntry | None:
        ...

    @abstractmethod
    async def get_fields_without_definition(self, database_id: str) -> list[FieldEntry]:
        """Return all fields with no business_definition — candidates for EnrichGraph."""
        ...

    @abstractmethod
    async def get_pending_reviews(self, review_type: str | None = None) -> list[ReviewItem]:
        ...

    # ── Snapshots ─────────────────────────────────────────────────────────────

    @abstractmethod
    async def save_snapshot(
        self,
        connector_id: str,
        database_name: str,
        schema_name: str | None,
        snapshot_data: dict,
    ) -> SchemaSnapshot:
        ...

    @abstractmethod
    async def get_latest_snapshot(
        self,
        connector_id: str,
        database_name: str,
        schema_name: str | None = None,
    ) -> SchemaSnapshot | None:
        ...

    @abstractmethod
    async def get_previous_snapshot(
        self,
        connector_id: str,
        database_name: str,
        schema_name: str | None = None,
        before_id: str | None = None,
    ) -> SchemaSnapshot | None:
        """Return the snapshot immediately before `before_id`, or the latest if before_id is None."""
        ...

    @abstractmethod
    async def save_diff(
        self,
        connector_id: str,
        previous_snapshot_id: str | None,
        current_snapshot_id: str,
        added_tables: list,
        removed_tables: list,
        added_fields: dict,
        removed_fields: dict,
        changed_fields: dict,
    ) -> SchemaDiff:
        ...

    # ── Events ────────────────────────────────────────────────────────────────

    @abstractmethod
    async def append_event(
        self,
        event_type: str,
        entity_type: str,
        entity_id: str | None = None,
        connector_id: str | None = None,
        details: dict | None = None,
    ) -> CatalogEvent:
        ...

    # ── Review items ──────────────────────────────────────────────────────────

    @abstractmethod
    async def create_review_item(
        self,
        field_id: str,
        review_type: str,
        suggested_value: dict | None = None,
    ) -> ReviewItem:
        ...

    @abstractmethod
    async def resolve_review_item(
        self,
        review_item_id: str,
        status: str,
        final_value: dict | None = None,
    ) -> ReviewItem:
        ...
