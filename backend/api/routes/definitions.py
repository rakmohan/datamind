"""
Definitions routes — business definition management and enrichment.

GET  /definitions/pending/{connector_id}         fields without business_definition
POST /definitions/bootstrap/{connector_id}       generate definitions for all unenriched fields
POST /definitions/bulk-accept                    accept multiple definitions in one request
GET  /definitions/search?q=...                   semantic search in Qdrant
PATCH /definitions/{field_id}                    accept / edit a generated definition
POST /definitions/seed/{connector_id}            seed Qdrant from tech_definitions
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from api.deps import get_ctx, get_store
from logger import get_logger

router = APIRouter()
logger = get_logger(__name__)


class DefinitionAccept(BaseModel):
    business_definition: str
    definition_source: str = "user"


class BulkDefinitionItem(BaseModel):
    field_id: str
    business_definition: str
    definition_source: str = "llm"


class BulkAcceptRequest(BaseModel):
    connector_id: str
    definitions: list[BulkDefinitionItem]


@router.get("/pending/{connector_id}")
async def pending_definitions(connector_id: str, store=Depends(get_store)) -> list[dict]:
    """Return all fields that have no business_definition."""
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    fields = await store.get_fields_without_definition(db.id)
    return [
        {
            "id":              f.id,
            "name":            f.name,
            "storage_type":    f.storage_type,
            "semantic_type":   f.semantic_type,
            "tech_definition": f.tech_definition,
            "table_id":        f.table_id,
        }
        for f in fields
    ]


@router.post("/bootstrap/{connector_id}")
async def bootstrap_definitions(
    connector_id: str,
    accept: bool = Query(
        default=False,
        description=(
            "If true, auto-accept all generated definitions and index them in Qdrant. "
            "If false (default), returns suggestions only — review and use "
            "POST /definitions/bulk-accept or PATCH /definitions/{field_id} to accept."
        ),
    ),
    min_confidence: float = Query(
        default=0.0,
        ge=0.0,
        le=1.0,
        description=(
            "When accept=true, only accept definitions with confidence >= this value. "
            "Recommended: 0.7 to skip low-confidence cold-start definitions."
        ),
    ),
    ctx=Depends(get_ctx),
) -> dict:
    """
    Generate business definitions for all fields without one.

    - `accept=false` (default): returns suggestions for review.
    - `accept=true`: auto-accepts all definitions above min_confidence threshold
      and indexes them in Qdrant immediately.
    - `accept=true&min_confidence=0.7`: auto-accepts only high-confidence definitions;
      low-confidence ones are returned as suggestions for manual review.
    """
    store = ctx.store
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    definitions = await ctx.enrich_service.bootstrap(
        connector_id=connector_id,
        database_id=db.id,
        database_name=db.name,
    )

    accepted_count = 0
    skipped_count = 0

    if accept:
        for d in definitions:
            if d.confidence < min_confidence:
                skipped_count += 1
                continue
            try:
                # Resolve table/schema context for Qdrant payload
                field_entry = await store.get_field(d.field_id)
                await ctx.enrich_service.accept_definition(
                    definition=d,
                    connector_id=connector_id,
                    table_id=field_entry.table_id if field_entry else "",
                    schema_id="",
                    database_name=db.name,
                    schema_name="",
                    semantic_type=field_entry.semantic_type if field_entry else None,
                )
                accepted_count += 1
            except Exception as exc:
                logger.warning(
                    "bootstrap auto-accept failed",
                    field_id=d.field_id,
                    error=str(exc),
                )
                skipped_count += 1

    return {
        "connector_id":            connector_id,
        "definitions_generated":   len(definitions),
        "definitions_accepted":    accepted_count,
        "definitions_skipped":     skipped_count,
        "definitions": [
            {
                "field_id":            d.field_id,
                "field_name":          d.field_name,
                "business_definition": d.business_definition,
                "definition_source":   d.definition_source,
                "confidence":          d.confidence,
                "rag_context_count":   len(d.rag_context),
                "accepted":            accept and d.confidence >= min_confidence,
            }
            for d in definitions
        ],
    }


@router.post("/bulk-accept")
async def bulk_accept_definitions(
    body: BulkAcceptRequest,
    ctx=Depends(get_ctx),
) -> dict:
    """
    Accept multiple definitions in a single request.

    Typical workflow:
      1. POST /definitions/bootstrap/{connector_id}  → get suggestions with confidence scores
      2. Filter client-side (e.g. confidence >= 0.7)
      3. POST /definitions/bulk-accept               → persist and index all at once

    Each item requires field_id and business_definition.
    definition_source defaults to "llm" — set to "user" if a human edited the text.
    """
    store = ctx.store
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == body.connector_id), None)
    database_name = db.name if db else body.connector_id

    accepted: list[str] = []
    failed: list[dict] = []

    for item in body.definitions:
        try:
            field_entry = await store.get_field(item.field_id)
            if field_entry is None:
                failed.append({"field_id": item.field_id, "reason": "field not found"})
                continue

            from services.types import Definition

            definition = Definition(
                field_id=item.field_id,
                field_name=field_entry.name,
                table_name="",
                schema_name="",
                business_definition=item.business_definition,
                definition_source=item.definition_source,
                tech_definition=field_entry.tech_definition,
            )

            await ctx.enrich_service.accept_definition(
                definition=definition,
                connector_id=body.connector_id,
                table_id=field_entry.table_id,
                schema_id="",
                database_name=database_name,
                schema_name="",
                semantic_type=field_entry.semantic_type,
            )
            accepted.append(item.field_id)
        except Exception as exc:
            logger.warning(
                "bulk_accept: failed",
                field_id=item.field_id,
                error=str(exc),
            )
            failed.append({"field_id": item.field_id, "reason": str(exc)})

    return {
        "connector_id":   body.connector_id,
        "total":          len(body.definitions),
        "accepted":       len(accepted),
        "failed":         len(failed),
        "failed_details": failed,
    }


@router.post("/seed/{connector_id}")
async def seed_definitions(connector_id: str, ctx=Depends(get_ctx)) -> dict:
    """
    Seed Qdrant from existing tech_definitions.
    Run this before bootstrap() to improve RAG quality.
    """
    store = ctx.store
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    seeded = await ctx.enrich_service.seed_tech_definitions(
        connector_id=connector_id,
        database_id=db.id,
        database_name=db.name,
    )
    return {"connector_id": connector_id, "seeded": seeded}


@router.get("/search")
async def search_definitions(
    q: str = Query(..., description="Search query — field name or description keywords"),
    semantic_type: str | None = Query(default=None),
    top_k: int = Query(default=5, le=20),
    ctx=Depends(get_ctx),
) -> list[dict]:
    """Semantic search in Qdrant for similar field definitions."""
    results = await ctx.enrich_service.lookup_similar(
        field_name=q, semantic_type=semantic_type, top_k=top_k
    )
    return [
        {
            "field_name":          r.field_name,
            "table_name":          r.table_name,
            "schema_name":         r.schema_name,
            "database_name":       r.database_name,
            "semantic_type":       r.semantic_type,
            "business_definition": r.business_definition,
            "tech_definition":     r.tech_definition,
            "definition_source":   r.definition_source,
            "score":               r.score,
        }
        for r in results
    ]


@router.patch("/{field_id}")
async def accept_definition(
    field_id: str,
    body: DefinitionAccept,
    connector_id: str = Query(..., description="Connector ID for Qdrant indexing context"),
    ctx=Depends(get_ctx),
) -> dict:
    """
    Accept (or edit and accept) a generated business definition.
    Persists to PostgreSQL and indexes in Qdrant.
    """
    store = ctx.store
    field_entry = await store.get_field(field_id)
    if field_entry is None:
        raise HTTPException(status_code=404, detail=f"Field '{field_id}' not found")

    from connectors.types import FieldMeta
    from services.types import Definition

    definition = Definition(
        field_id=field_id,
        field_name=field_entry.name,
        table_name="",
        schema_name="",
        business_definition=body.business_definition,
        definition_source=body.definition_source,
        tech_definition=field_entry.tech_definition,
    )

    # Resolve table/schema for Qdrant payload
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    database_name = db.name if db else connector_id

    await ctx.enrich_service.accept_definition(
        definition=definition,
        connector_id=connector_id,
        table_id=field_entry.table_id,
        schema_id="",
        database_name=database_name,
        schema_name="",
        semantic_type=field_entry.semantic_type,
    )

    return {
        "field_id":            field_id,
        "business_definition": body.business_definition,
        "definition_source":   body.definition_source,
        "qdrant_indexed":      True,
    }
