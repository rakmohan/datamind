"""
Quality routes.

GET /quality/{connector_id}                  all table scores for a database
GET /quality/{connector_id}/{schema}         all table scores in a schema
GET /quality/{connector_id}/{schema}/{table} score for a specific table
POST /quality/{connector_id}/{schema}/{table}/refresh  re-score a table
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_ctx, get_store
from logger import get_logger

router = APIRouter()
logger = get_logger(__name__)


@router.get("/{connector_id}")
async def list_quality(connector_id: str, store=Depends(get_store)) -> list[dict]:
    """Return quality scores for all tables in a database."""
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    schemas = await store.list_schemas(db.id)
    result = []
    for schema_entry in schemas:
        tables = await store.list_tables(schema_entry.id)
        for t in tables:
            result.append({
                "schema":        schema_entry.name,
                "table":         t.name,
                "quality_score": t.quality_score,
                "row_count":     t.row_count,
                "last_scanned_at": t.last_scanned_at.isoformat() if t.last_scanned_at else None,
            })
    return result


@router.get("/{connector_id}/{schema}")
async def list_quality_schema(
    connector_id: str, schema: str, store=Depends(get_store)
) -> list[dict]:
    """Return quality scores for all tables in a schema."""
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    schemas = await store.list_schemas(db.id)
    schema_entry = next((s for s in schemas if s.name == schema), None)
    if schema_entry is None:
        raise HTTPException(status_code=404, detail=f"Schema '{schema}' not found")

    tables = await store.list_tables(schema_entry.id)
    return [
        {
            "schema":        schema,
            "table":         t.name,
            "quality_score": t.quality_score,
            "row_count":     t.row_count,
            "last_scanned_at": t.last_scanned_at.isoformat() if t.last_scanned_at else None,
        }
        for t in tables
    ]


@router.get("/{connector_id}/{schema}/{table}")
async def get_quality(
    connector_id: str, schema: str, table: str, store=Depends(get_store)
) -> dict:
    """Return quality score detail for a specific table."""
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    schemas = await store.list_schemas(db.id)
    schema_entry = next((s for s in schemas if s.name == schema), None)
    if schema_entry is None:
        raise HTTPException(status_code=404, detail=f"Schema '{schema}' not found")

    tables = await store.list_tables(schema_entry.id)
    table_entry = next((t for t in tables if t.name == table), None)
    if table_entry is None:
        raise HTTPException(status_code=404, detail=f"Table '{table}' not found")

    return {
        "connector_id":  connector_id,
        "schema":        schema,
        "table":         table,
        "quality_score": table_entry.quality_score,
        "row_count":     table_entry.row_count,
        "last_scanned_at": table_entry.last_scanned_at.isoformat() if table_entry.last_scanned_at else None,
        "version":       table_entry.version,
    }


@router.post("/{connector_id}/{schema}/{table}/refresh")
async def refresh_quality(
    connector_id: str, schema: str, table: str, ctx=Depends(get_ctx)
) -> dict:
    """Re-compute quality score for a single table on demand."""
    store = ctx.store
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    schemas = await store.list_schemas(db.id)
    schema_entry = next((s for s in schemas if s.name == schema), None)
    if schema_entry is None:
        raise HTTPException(status_code=404, detail=f"Schema '{schema}' not found")

    tables = await store.list_tables(schema_entry.id)
    table_entry = next((t for t in tables if t.name == table), None)
    if table_entry is None:
        raise HTTPException(status_code=404, detail=f"Table '{table}' not found")

    score = await ctx.quality_service.score_table(
        connector_id=connector_id,
        schema=schema,
        table=table,
        table_id=table_entry.id,
    )
    return {
        "connector_id": connector_id,
        "schema":       schema,
        "table":        table,
        "overall":      score.overall,
        "completeness": score.dimensions.completeness,
        "uniqueness":   score.dimensions.uniqueness,
        "freshness":    score.dimensions.freshness,
        "row_count":    score.row_count,
        "below_threshold": score.below_threshold,
    }
