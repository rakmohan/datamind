"""
PostgresCatalogStore — SQLAlchemy + asyncpg implementation of CatalogStore.

Uses a single shared async engine and per-operation sessions.
The engine is created lazily on first use.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import AsyncGenerator

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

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
from catalog.store import CatalogStore
from logger import get_logger

logger = get_logger(__name__)


class PostgresCatalogStore(CatalogStore):
    """
    Async PostgreSQL-backed catalog store.

    Args:
        dsn: asyncpg DSN, e.g.
             "postgresql+asyncpg://datamind:datamind@localhost:5432/datamind"
    """

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker | None = None

    # ── Engine & session ──────────────────────────────────────────────────────

    def _get_engine(self) -> AsyncEngine:
        if self._engine is None:
            self._engine = create_async_engine(
                self._dsn,
                echo=False,
                pool_size=5,
                max_overflow=10,
            )
            self._session_factory = async_sessionmaker(
                self._engine,
                expire_on_commit=False,
                class_=AsyncSession,
            )
            logger.info("catalog postgres engine created", dsn=_safe_dsn(self._dsn))
        return self._engine

    def _session(self) -> AsyncSession:
        self._get_engine()   # ensure factory is initialised
        return self._session_factory()  # type: ignore[misc]

    async def close(self) -> None:
        if self._engine:
            await self._engine.dispose()
            self._engine = None
            logger.info("catalog postgres engine closed")

    # ── Upsert ────────────────────────────────────────────────────────────────

    async def upsert_database(
        self, connector_id: str, name: str, db_type: str
    ) -> DatabaseEntry:
        async with self._session() as s, s.begin():
            result = await s.execute(
                select(DatabaseEntry).where(
                    DatabaseEntry.connector_id == connector_id,
                    DatabaseEntry.name == name,
                )
            )
            entry = result.scalar_one_or_none()
            if entry is None:
                entry = DatabaseEntry(
                    connector_id=connector_id, name=name, db_type=db_type
                )
                s.add(entry)
            else:
                entry.db_type = db_type
        return entry

    async def upsert_schema(self, database_id: str, name: str | None) -> SchemaEntry:
        async with self._session() as s, s.begin():
            result = await s.execute(
                select(SchemaEntry).where(
                    SchemaEntry.database_id == database_id,
                    SchemaEntry.name == name,
                )
            )
            entry = result.scalar_one_or_none()
            if entry is None:
                entry = SchemaEntry(database_id=database_id, name=name)
                s.add(entry)
        return entry

    async def upsert_table(
        self,
        schema_id: str,
        name: str,
        description: str | None = None,
        row_count: int | None = None,
    ) -> TableEntry:
        async with self._session() as s, s.begin():
            result = await s.execute(
                select(TableEntry).where(
                    TableEntry.schema_id == schema_id,
                    TableEntry.name == name,
                )
            )
            entry = result.scalar_one_or_none()
            if entry is None:
                entry = TableEntry(
                    schema_id=schema_id,
                    name=name,
                    description=description,
                    row_count=row_count,
                )
                s.add(entry)
            else:
                if description is not None:
                    entry.description = description
                if row_count is not None:
                    entry.row_count = row_count
        return entry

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
        async with self._session() as s, s.begin():
            result = await s.execute(
                select(FieldEntry).where(
                    FieldEntry.table_id == table_id,
                    FieldEntry.name == name,
                )
            )
            entry = result.scalar_one_or_none()
            if entry is None:
                entry = FieldEntry(
                    table_id=table_id,
                    name=name,
                    storage_type=storage_type,
                    ordinal_position=ordinal_position,
                    is_nullable=is_nullable,
                    is_primary_key=is_primary_key,
                    is_foreign_key=is_foreign_key,
                    tech_definition=tech_definition,
                )
                s.add(entry)
            else:
                entry.storage_type = storage_type
                entry.ordinal_position = ordinal_position
                entry.is_nullable = is_nullable
                entry.is_primary_key = is_primary_key
                entry.is_foreign_key = is_foreign_key
                # Only overwrite tech_definition if we have a new value
                if tech_definition is not None:
                    entry.tech_definition = tech_definition
        return entry

    # ── Classification & definition ───────────────────────────────────────────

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
        async with self._session() as s, s.begin():
            entry = await s.get(FieldEntry, field_id)
            if entry is None:
                raise KeyError(f"FieldEntry {field_id} not found")
            entry.semantic_type = semantic_type
            entry.privacy_class = privacy_class
            entry.ip_class = ip_class
            entry.pii = pii
            entry.pci = pci
            entry.phi = phi
            entry.classification_confidence = confidence
        return entry

    async def update_field_definition(
        self,
        field_id: str,
        business_definition: str,
        definition_source: str,
        qdrant_indexed: bool = False,
    ) -> FieldEntry:
        async with self._session() as s, s.begin():
            entry = await s.get(FieldEntry, field_id)
            if entry is None:
                raise KeyError(f"FieldEntry {field_id} not found")
            entry.business_definition = business_definition
            entry.definition_source = definition_source
            entry.qdrant_indexed = qdrant_indexed
        return entry

    async def update_table_quality(
        self,
        table_id: str,
        quality_score: float,
        row_count: int | None = None,
        last_scanned_at: datetime | None = None,
    ) -> TableEntry:
        async with self._session() as s, s.begin():
            entry = await s.get(TableEntry, table_id)
            if entry is None:
                raise KeyError(f"TableEntry {table_id} not found")
            entry.quality_score = quality_score
            if row_count is not None:
                entry.row_count = row_count
            entry.last_scanned_at = last_scanned_at or datetime.now(timezone.utc)
        return entry

    # ── Read ──────────────────────────────────────────────────────────────────

    async def get_database(self, connector_id: str, name: str) -> DatabaseEntry | None:
        async with self._session() as s:
            result = await s.execute(
                select(DatabaseEntry).where(
                    DatabaseEntry.connector_id == connector_id,
                    DatabaseEntry.name == name,
                )
            )
            return result.scalar_one_or_none()

    async def list_databases(self) -> list[DatabaseEntry]:
        async with self._session() as s:
            result = await s.execute(select(DatabaseEntry).order_by(DatabaseEntry.name))
            return list(result.scalars().all())

    async def list_schemas(self, database_id: str) -> list[SchemaEntry]:
        async with self._session() as s:
            result = await s.execute(
                select(SchemaEntry)
                .where(SchemaEntry.database_id == database_id)
                .order_by(SchemaEntry.name)
            )
            return list(result.scalars().all())

    async def list_tables(self, schema_id: str) -> list[TableEntry]:
        async with self._session() as s:
            result = await s.execute(
                select(TableEntry)
                .where(TableEntry.schema_id == schema_id)
                .order_by(TableEntry.name)
            )
            return list(result.scalars().all())

    async def list_fields(self, table_id: str) -> list[FieldEntry]:
        async with self._session() as s:
            result = await s.execute(
                select(FieldEntry)
                .where(FieldEntry.table_id == table_id)
                .order_by(FieldEntry.ordinal_position)
            )
            return list(result.scalars().all())

    async def get_field(self, field_id: str) -> FieldEntry | None:
        async with self._session() as s:
            return await s.get(FieldEntry, field_id)

    async def get_fields_without_definition(self, database_id: str) -> list[FieldEntry]:
        """Return all fields with no business_definition, across all schemas and tables."""
        async with self._session() as s:
            result = await s.execute(
                select(FieldEntry)
                .join(TableEntry, FieldEntry.table_id == TableEntry.id)
                .join(SchemaEntry, TableEntry.schema_id == SchemaEntry.id)
                .where(
                    SchemaEntry.database_id == database_id,
                    FieldEntry.business_definition.is_(None),
                )
                .order_by(FieldEntry.id)
            )
            return list(result.scalars().all())

    async def get_pending_reviews(self, review_type: str | None = None) -> list[ReviewItem]:
        async with self._session() as s:
            q = select(ReviewItem).where(ReviewItem.status == "pending")
            if review_type:
                q = q.where(ReviewItem.review_type == review_type)
            result = await s.execute(q.order_by(ReviewItem.created_at))
            return list(result.scalars().all())

    # ── Snapshots ─────────────────────────────────────────────────────────────

    async def save_snapshot(
        self,
        connector_id: str,
        database_name: str,
        schema_name: str | None,
        snapshot_data: dict,
    ) -> SchemaSnapshot:
        async with self._session() as s, s.begin():
            snap = SchemaSnapshot(
                connector_id=connector_id,
                database_name=database_name,
                schema_name=schema_name,
                snapshot_data=snapshot_data,
            )
            s.add(snap)
        return snap

    async def get_latest_snapshot(
        self,
        connector_id: str,
        database_name: str,
        schema_name: str | None = None,
    ) -> SchemaSnapshot | None:
        async with self._session() as s:
            q = (
                select(SchemaSnapshot)
                .where(
                    SchemaSnapshot.connector_id == connector_id,
                    SchemaSnapshot.database_name == database_name,
                    SchemaSnapshot.schema_name == schema_name,
                )
                .order_by(SchemaSnapshot.created_at.desc())
                .limit(1)
            )
            result = await s.execute(q)
            return result.scalar_one_or_none()

    async def get_previous_snapshot(
        self,
        connector_id: str,
        database_name: str,
        schema_name: str | None = None,
        before_id: str | None = None,
    ) -> SchemaSnapshot | None:
        async with self._session() as s:
            q = (
                select(SchemaSnapshot)
                .where(
                    SchemaSnapshot.connector_id == connector_id,
                    SchemaSnapshot.database_name == database_name,
                    SchemaSnapshot.schema_name == schema_name,
                )
                .order_by(SchemaSnapshot.created_at.desc())
            )
            if before_id:
                # Exclude the snapshot we just inserted
                q = q.where(SchemaSnapshot.id != before_id)
            q = q.limit(1)
            result = await s.execute(q)
            return result.scalar_one_or_none()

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
        async with self._session() as s, s.begin():
            diff = SchemaDiff(
                connector_id=connector_id,
                previous_snapshot_id=previous_snapshot_id,
                current_snapshot_id=current_snapshot_id,
                added_tables=added_tables,
                removed_tables=removed_tables,
                added_fields=added_fields,
                removed_fields=removed_fields,
                changed_fields=changed_fields,
            )
            s.add(diff)
        return diff

    # ── Events ────────────────────────────────────────────────────────────────

    async def append_event(
        self,
        event_type: str,
        entity_type: str,
        entity_id: str | None = None,
        connector_id: str | None = None,
        details: dict | None = None,
    ) -> CatalogEvent:
        async with self._session() as s, s.begin():
            event = CatalogEvent(
                event_type=event_type,
                entity_type=entity_type,
                entity_id=entity_id,
                connector_id=connector_id,
                details=details,
            )
            s.add(event)
        return event

    # ── Review items ──────────────────────────────────────────────────────────

    async def create_review_item(
        self,
        field_id: str,
        review_type: str,
        suggested_value: dict | None = None,
    ) -> ReviewItem:
        async with self._session() as s, s.begin():
            item = ReviewItem(
                field_id=field_id,
                review_type=review_type,
                suggested_value=suggested_value,
            )
            s.add(item)
        return item

    async def resolve_review_item(
        self,
        review_item_id: str,
        status: str,
        final_value: dict | None = None,
    ) -> ReviewItem:
        async with self._session() as s, s.begin():
            item = await s.get(ReviewItem, review_item_id)
            if item is None:
                raise KeyError(f"ReviewItem {review_item_id} not found")
            item.status = status
            item.final_value = final_value
            item.resolved_at = datetime.now(timezone.utc)
        return item


# ── Helper ────────────────────────────────────────────────────────────────────

def _safe_dsn(dsn: str) -> str:
    """Redact password from DSN for logging."""
    try:
        from urllib.parse import urlparse, urlunparse
        p = urlparse(dsn)
        safe = p._replace(netloc=f"{p.username}:***@{p.hostname}:{p.port}")
        return urlunparse(safe)
    except Exception:
        return "<dsn>"
