"""Initial catalog schema

Revision ID: 0001
Revises:
Create Date: 2026-04-17
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── catalog_database ──────────────────────────────────────────────────────
    op.create_table(
        "catalog_database",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("connector_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("db_type", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("connector_id", "name", name="uq_catalog_database_connector_name"),
    )
    op.create_index("ix_catalog_database_connector_id", "catalog_database", ["connector_id"])

    # ── catalog_schema ────────────────────────────────────────────────────────
    op.create_table(
        "catalog_schema",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "database_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("catalog_database.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(256), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("database_id", "name", name="uq_catalog_schema_database_name"),
    )

    # ── catalog_table ─────────────────────────────────────────────────────────
    op.create_table(
        "catalog_table",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "schema_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("catalog_schema.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("row_count", sa.Integer, nullable=True),
        sa.Column("quality_score", sa.Float, nullable=True),
        sa.Column("last_scanned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer, default=1, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("schema_id", "name", name="uq_catalog_table_schema_name"),
    )

    # ── catalog_field ─────────────────────────────────────────────────────────
    op.create_table(
        "catalog_field",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "table_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("catalog_table.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("ordinal_position", sa.Integer, default=0, nullable=False),
        sa.Column("storage_type", sa.String(128), nullable=False),
        sa.Column("semantic_type", sa.String(64), nullable=True),
        sa.Column("privacy_class", sa.String(32), nullable=True),
        sa.Column("ip_class", sa.String(32), nullable=True),
        sa.Column("pii", sa.Boolean, default=False, nullable=False),
        sa.Column("pci", sa.Boolean, default=False, nullable=False),
        sa.Column("phi", sa.Boolean, default=False, nullable=False),
        sa.Column("is_nullable", sa.Boolean, default=True, nullable=False),
        sa.Column("is_primary_key", sa.Boolean, default=False, nullable=False),
        sa.Column("is_foreign_key", sa.Boolean, default=False, nullable=False),
        sa.Column("tech_definition", sa.Text, nullable=True),
        sa.Column("business_definition", sa.Text, nullable=True),
        sa.Column("definition_source", sa.String(32), nullable=True),
        sa.Column("qdrant_indexed", sa.Boolean, default=False, nullable=False),
        sa.Column("classification_confidence", sa.Float, nullable=True),
        sa.Column("quality_score", sa.Float, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("table_id", "name", name="uq_catalog_field_table_name"),
    )

    # ── catalog_schema_snapshot ───────────────────────────────────────────────
    op.create_table(
        "catalog_schema_snapshot",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("connector_id", sa.String(128), nullable=False),
        sa.Column("database_name", sa.String(256), nullable=False),
        sa.Column("schema_name", sa.String(256), nullable=True),
        sa.Column("snapshot_data", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_catalog_schema_snapshot_connector_id",
        "catalog_schema_snapshot",
        ["connector_id"],
    )

    # ── catalog_schema_diff ───────────────────────────────────────────────────
    op.create_table(
        "catalog_schema_diff",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("connector_id", sa.String(128), nullable=False),
        sa.Column(
            "previous_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("catalog_schema_snapshot.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "current_snapshot_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("catalog_schema_snapshot.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("added_tables", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("removed_tables", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("added_fields", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("removed_fields", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("changed_fields", postgresql.JSON(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_catalog_schema_diff_connector_id", "catalog_schema_diff", ["connector_id"]
    )

    # ── catalog_event ─────────────────────────────────────────────────────────
    op.create_table(
        "catalog_event",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=True),
        sa.Column("connector_id", sa.String(128), nullable=True),
        sa.Column("details", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_catalog_event_event_type", "catalog_event", ["event_type"])
    op.create_index("ix_catalog_event_entity_id", "catalog_event", ["entity_id"])
    op.create_index("ix_catalog_event_created_at", "catalog_event", ["created_at"])

    # ── catalog_review_item ───────────────────────────────────────────────────
    op.create_table(
        "catalog_review_item",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column(
            "field_id",
            postgresql.UUID(as_uuid=False),
            sa.ForeignKey("catalog_field.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("review_type", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, default="pending"),
        sa.Column("suggested_value", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("final_value", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_catalog_review_item_field_id", "catalog_review_item", ["field_id"])
    op.create_index("ix_catalog_review_item_status", "catalog_review_item", ["status"])


def downgrade() -> None:
    op.drop_table("catalog_review_item")
    op.drop_table("catalog_event")
    op.drop_table("catalog_schema_diff")
    op.drop_table("catalog_schema_snapshot")
    op.drop_table("catalog_field")
    op.drop_table("catalog_table")
    op.drop_table("catalog_schema")
    op.drop_table("catalog_database")
