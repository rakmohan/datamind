"""
SQLAlchemy ORM models for the DataMind catalog store.

Hierarchy:
    DatabaseEntry → SchemaEntry → TableEntry → FieldEntry

Supporting tables:
    SchemaSnapshot  — immutable versioned scan result (JSONB)
    SchemaDiff      — diff between two snapshots (JSONB)
    CatalogEvent    — audit log of all state changes
    ReviewItem      — pending HitL confirmations

All primary keys are UUIDs. All timestamps are timezone-aware UTC.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum as PyEnum

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── Base ──────────────────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ── Enums ─────────────────────────────────────────────────────────────────────

class PrivacyClass(str, PyEnum):
    PUBLIC           = "PUBLIC"
    INTERNAL         = "INTERNAL"
    SENSITIVE        = "SENSITIVE"
    HIGHLY_SENSITIVE = "HIGHLY_SENSITIVE"


class IPClass(str, PyEnum):
    PUBLIC       = "PUBLIC"
    INTERNAL     = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    RESTRICTED   = "RESTRICTED"


class DefinitionSource(str, PyEnum):
    USER       = "user"          # manually entered
    LLM        = "llm"           # LLM cold start
    LLM_RAG    = "llm_rag"       # LLM + RAG context
    LLM_TECH   = "llm_tech"      # LLM + tech_definition only
    SEED       = "seed"          # seeded from INFORMATION_SCHEMA


class ReviewStatus(str, PyEnum):
    PENDING    = "pending"
    APPROVED   = "approved"
    REJECTED   = "rejected"
    OVERRIDDEN = "overridden"


class EventType(str, PyEnum):
    SCAN_STARTED          = "scan_started"
    SCAN_COMPLETED        = "scan_completed"
    SCHEMA_DIFF_DETECTED  = "schema_diff_detected"
    FIELD_CLASSIFIED      = "field_classified"
    QUALITY_SCORED        = "quality_scored"
    DEFINITION_GENERATED  = "definition_generated"
    DEFINITION_ACCEPTED   = "definition_accepted"
    USER_OVERRIDE         = "user_override"
    REVIEW_REQUESTED      = "review_requested"
    REVIEW_RESOLVED       = "review_resolved"


# ── Catalog hierarchy ─────────────────────────────────────────────────────────

class DatabaseEntry(Base):
    __tablename__ = "catalog_database"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    connector_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    db_type: Mapped[str] = mapped_column(String(64), nullable=False)   # bigquery | postgres
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    schemas: Mapped[list[SchemaEntry]] = relationship(
        "SchemaEntry", back_populates="database", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("connector_id", "name", name="uq_catalog_database_connector_name"),
    )


class SchemaEntry(Base):
    __tablename__ = "catalog_schema"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    database_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("catalog_database.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str | None] = mapped_column(String(256), nullable=True)   # NULL for TWO_LEVEL
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    database: Mapped[DatabaseEntry] = relationship("DatabaseEntry", back_populates="schemas")
    tables: Mapped[list[TableEntry]] = relationship(
        "TableEntry", back_populates="schema", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("database_id", "name", name="uq_catalog_schema_database_name"),
    )


class TableEntry(Base):
    __tablename__ = "catalog_table"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    schema_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("catalog_schema.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    schema: Mapped[SchemaEntry] = relationship("SchemaEntry", back_populates="tables")
    fields: Mapped[list[FieldEntry]] = relationship(
        "FieldEntry", back_populates="table", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("schema_id", "name", name="uq_catalog_table_schema_name"),
    )


class FieldEntry(Base):
    __tablename__ = "catalog_field"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    table_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("catalog_table.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    ordinal_position: Mapped[int] = mapped_column(Integer, default=0)
    storage_type: Mapped[str] = mapped_column(String(128), nullable=False)
    semantic_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    privacy_class: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=PrivacyClass.INTERNAL.value
    )
    ip_class: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=IPClass.INTERNAL.value
    )
    pii: Mapped[bool] = mapped_column(Boolean, default=False)
    pci: Mapped[bool] = mapped_column(Boolean, default=False)
    phi: Mapped[bool] = mapped_column(Boolean, default=False)
    is_nullable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_primary_key: Mapped[bool] = mapped_column(Boolean, default=False)
    is_foreign_key: Mapped[bool] = mapped_column(Boolean, default=False)

    # Definitions
    tech_definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    business_definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    definition_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    qdrant_indexed: Mapped[bool] = mapped_column(Boolean, default=False)

    # Classification metadata
    classification_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    table: Mapped[TableEntry] = relationship("TableEntry", back_populates="fields")
    review_items: Mapped[list[ReviewItem]] = relationship(
        "ReviewItem", back_populates="field", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("table_id", "name", name="uq_catalog_field_table_name"),
    )


# ── Snapshots & diffs ─────────────────────────────────────────────────────────

class SchemaSnapshot(Base):
    """
    Immutable record of a full schema scan. Never mutated after insert.
    Used as the baseline for SchemaDiff computation.
    """
    __tablename__ = "catalog_schema_snapshot"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    connector_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    database_name: Mapped[str] = mapped_column(String(256), nullable=False)
    schema_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    snapshot_data: Mapped[dict] = mapped_column(JSON, nullable=False)   # full serialised schema
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class SchemaDiff(Base):
    """
    Computed diff between two SchemaSnapshot records.
    Persisted so the UI can show evolution history without re-computing.
    """
    __tablename__ = "catalog_schema_diff"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    connector_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    previous_snapshot_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("catalog_schema_snapshot.id", ondelete="SET NULL"),
        nullable=True,
    )
    current_snapshot_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("catalog_schema_snapshot.id", ondelete="CASCADE"),
        nullable=False,
    )
    added_tables: Mapped[list] = mapped_column(JSON, default=list)
    removed_tables: Mapped[list] = mapped_column(JSON, default=list)
    added_fields: Mapped[dict] = mapped_column(JSON, default=dict)    # table → [field]
    removed_fields: Mapped[dict] = mapped_column(JSON, default=dict)
    changed_fields: Mapped[dict] = mapped_column(JSON, default=dict)  # table → [{field, old, new}]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


# ── Audit & HitL ─────────────────────────────────────────────────────────────

class CatalogEvent(Base):
    """Append-only audit log. Never updated or deleted."""
    __tablename__ = "catalog_event"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)   # database|schema|table|field
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    connector_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class ReviewItem(Base):
    """Pending HitL confirmation — raised for HIGHLY_SENSITIVE/PHI fields."""
    __tablename__ = "catalog_review_item"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    field_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("catalog_field.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    review_type: Mapped[str] = mapped_column(String(32), nullable=False)  # classification|definition
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ReviewStatus.PENDING.value, index=True
    )
    suggested_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    final_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    field: Mapped[FieldEntry] = relationship("FieldEntry", back_populates="review_items")
