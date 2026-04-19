"""
Catalog routes — browse and update the enriched data catalog.

GET  /catalog                                     list all databases
GET  /catalog/{connector_id}                      database + schemas
GET  /catalog/{connector_id}/{schema}             schema + tables
GET  /catalog/{connector_id}/{schema}/{table}     table + fields
GET  /catalog/{connector_id}/{schema}/{table}/{field}  field detail
PATCH /catalog/{connector_id}/{schema}/{table}/{field} update field
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from api.deps import get_ctx, get_store
from logger import get_logger

router = APIRouter()
logger = get_logger(__name__)


# ── Request/Response models ───────────────────────────────────────────────────

class FieldUpdate(BaseModel):
    business_definition: str | None = None
    definition_source: str | None = "user"
    semantic_type: str | None = None
    privacy_class: str | None = None
    ip_class: str | None = None


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("")
async def list_databases(store=Depends(get_store)) -> list[dict]:
    """List all scanned databases."""
    dbs = await store.list_databases()
    return [
        {
            "id": db.id,
            "connector_id": db.connector_id,
            "name": db.name,
            "db_type": db.db_type,
            "created_at": db.created_at.isoformat(),
        }
        for db in dbs
    ]


@router.get("/{connector_id}")
async def get_database(connector_id: str, store=Depends(get_store)) -> dict:
    """Return a database entry and its schemas."""
    # Find database by connector_id (most recent)
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    schemas = await store.list_schemas(db.id)
    return {
        "id":           db.id,
        "connector_id": db.connector_id,
        "name":         db.name,
        "db_type":      db.db_type,
        "schemas": [
            {"id": s.id, "name": s.name}
            for s in schemas
        ],
    }


@router.get("/{connector_id}/{schema}")
async def get_schema(connector_id: str, schema: str, store=Depends(get_store)) -> dict:
    """Return a schema and its tables."""
    db, schema_entry = await _resolve_schema(store, connector_id, schema)

    tables = await store.list_tables(schema_entry.id)
    return {
        "connector_id": connector_id,
        "schema":       schema,
        "tables": [
            {
                "id":            t.id,
                "name":          t.name,
                "row_count":     t.row_count,
                "quality_score": t.quality_score,
                "last_scanned_at": t.last_scanned_at.isoformat() if t.last_scanned_at else None,
            }
            for t in tables
        ],
    }


@router.get("/{connector_id}/{schema}/{table}")
async def get_table(connector_id: str, schema: str, table: str, store=Depends(get_store)) -> dict:
    """Return a table and all its fields with classification and definition data."""
    db, schema_entry = await _resolve_schema(store, connector_id, schema)
    table_entry = await _resolve_table(store, schema_entry.id, table)

    fields = await store.list_fields(table_entry.id)
    return {
        "connector_id":  connector_id,
        "schema":        schema,
        "table":         table,
        "row_count":     table_entry.row_count,
        "quality_score": table_entry.quality_score,
        "description":   table_entry.description,
        "last_scanned_at": table_entry.last_scanned_at.isoformat() if table_entry.last_scanned_at else None,
        "fields": [_field_summary(f) for f in fields],
    }


@router.get("/{connector_id}/{schema}/{table}/{field}")
async def get_field(
    connector_id: str, schema: str, table: str, field: str,
    store=Depends(get_store),
) -> dict:
    """Return full field detail including classification, definitions, and quality."""
    db, schema_entry = await _resolve_schema(store, connector_id, schema)
    table_entry = await _resolve_table(store, schema_entry.id, table)

    fields = await store.list_fields(table_entry.id)
    field_entry = next((f for f in fields if f.name == field), None)
    if field_entry is None:
        raise HTTPException(status_code=404, detail=f"Field '{field}' not found")

    return _field_detail(field_entry)


@router.patch("/{connector_id}/{schema}/{table}/{field}")
async def update_field(
    connector_id: str,
    schema: str,
    table: str,
    field: str,
    body: FieldUpdate,
    ctx=Depends(get_ctx),
) -> dict:
    """
    Update a field's business definition or classification.
    User-provided definitions are indexed in Qdrant for future RAG.
    """
    store = ctx.store
    db, schema_entry = await _resolve_schema(store, connector_id, schema)
    table_entry = await _resolve_table(store, schema_entry.id, table)

    fields = await store.list_fields(table_entry.id)
    field_entry = next((f for f in fields if f.name == field), None)
    if field_entry is None:
        raise HTTPException(status_code=404, detail=f"Field '{field}' not found")

    # Update definition
    if body.business_definition is not None:
        field_entry = await store.update_field_definition(
            field_id=field_entry.id,
            business_definition=body.business_definition,
            definition_source=body.definition_source or "user",
        )

        # Index in Qdrant for future RAG
        try:
            from connectors.types import FieldMeta
            from services.types import Definition
            definition = Definition(
                field_id=field_entry.id,
                field_name=field_entry.name,
                table_name=table,
                schema_name=schema,
                business_definition=body.business_definition,
                definition_source=body.definition_source or "user",
            )
            await ctx.enrich_service.accept_definition(
                definition=definition,
                connector_id=connector_id,
                table_id=table_entry.id,
                schema_id=schema_entry.id,
                database_name=db.name,
                schema_name=schema,
                semantic_type=field_entry.semantic_type,
            )
        except Exception as exc:
            logger.warning("catalog PATCH: qdrant index failed", error=str(exc))

        # Emit user_override event
        await store.append_event(
            event_type="user_override",
            entity_type="field",
            entity_id=field_entry.id,
            connector_id=connector_id,
            details={
                "field_name": field,
                "updated_fields": [k for k, v in body.model_dump().items() if v is not None],
            },
        )

    # Update classification (privacy override)
    if body.semantic_type or body.privacy_class or body.ip_class:
        field_entry = await store.update_field_classification(
            field_id=field_entry.id,
            semantic_type=body.semantic_type or field_entry.semantic_type,
            privacy_class=body.privacy_class or field_entry.privacy_class,
            ip_class=body.ip_class or field_entry.ip_class,
            pii=field_entry.pii,
            pci=field_entry.pci,
            phi=field_entry.phi,
        )

    return _field_detail(field_entry)


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _resolve_schema(store, connector_id: str, schema_name: str):
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    schemas = await store.list_schemas(db.id)
    schema_entry = next((s for s in schemas if s.name == schema_name), None)
    if schema_entry is None:
        raise HTTPException(status_code=404, detail=f"Schema '{schema_name}' not found")

    return db, schema_entry


async def _resolve_table(store, schema_id: str, table_name: str):
    tables = await store.list_tables(schema_id)
    table_entry = next((t for t in tables if t.name == table_name), None)
    if table_entry is None:
        raise HTTPException(status_code=404, detail=f"Table '{table_name}' not found")
    return table_entry


def _field_summary(f) -> dict:
    return {
        "id":              f.id,
        "name":            f.name,
        "storage_type":    f.storage_type,
        "semantic_type":   f.semantic_type,
        "privacy_class":   f.privacy_class,
        "pii":             f.pii,
        "pci":             f.pci,
        "phi":             f.phi,
        "has_definition":  bool(f.business_definition),
        "quality_score":   f.quality_score,
    }


def _field_detail(f) -> dict:
    return {
        "id":                      f.id,
        "name":                    f.name,
        "storage_type":            f.storage_type,
        "is_nullable":             f.is_nullable,
        "ordinal_position":        f.ordinal_position,
        "is_primary_key":          f.is_primary_key,
        "is_foreign_key":          f.is_foreign_key,
        "semantic_type":           f.semantic_type,
        "privacy_class":           f.privacy_class,
        "ip_class":                f.ip_class,
        "pii":                     f.pii,
        "pci":                     f.pci,
        "phi":                     f.phi,
        "classification_confidence": f.classification_confidence,
        "tech_definition":         f.tech_definition,
        "business_definition":     f.business_definition,
        "definition_source":       f.definition_source,
        "qdrant_indexed":          f.qdrant_indexed,
        "quality_score":           f.quality_score,
        "created_at":              f.created_at.isoformat() if f.created_at else None,
        "updated_at":              f.updated_at.isoformat() if f.updated_at else None,
    }
