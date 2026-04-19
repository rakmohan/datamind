"""
Privacy routes — PII/PCI/PHI classification and HitL review management.

GET  /privacy/{connector_id}              privacy summary for a database
GET  /privacy/{connector_id}/{schema}     privacy summary for a schema
GET  /privacy/review                      pending HitL review items
PATCH /privacy/review/{review_item_id}   resolve (approve/reject/override) a review item
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from api.deps import get_ctx, get_store
from catalog.models import ReviewStatus
from logger import get_logger

router = APIRouter()
logger = get_logger(__name__)


class ReviewResolution(BaseModel):
    status: str = "approved"          # approved | rejected | overridden
    final_semantic_type: str | None = None
    final_privacy_class: str | None = None
    final_ip_class: str | None = None


@router.get("/review")
async def list_pending_reviews(store=Depends(get_store)) -> list[dict]:
    """Return all pending HitL classification review items."""
    items = await store.get_pending_reviews(review_type="classification")
    return [
        {
            "id":              item.id,
            "field_id":        item.field_id,
            "review_type":     item.review_type,
            "status":          item.status,
            "suggested_value": item.suggested_value,
            "created_at":      item.created_at.isoformat(),
        }
        for item in items
    ]


@router.patch("/review/{review_item_id}")
async def resolve_review(
    review_item_id: str,
    body: ReviewResolution,
    ctx=Depends(get_ctx),
) -> dict:
    """
    Resolve a pending review item.
    status='approved'   — accept suggested classification
    status='rejected'   — revert to INTERNAL classification
    status='overridden' — use final_* values provided in body
    """
    store = ctx.store

    if body.status not in {s.value for s in ReviewStatus}:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid status: {body.status!r}. Valid: approved, rejected, overridden",
        )

    items = await store.get_pending_reviews()
    item = next((i for i in items if i.id == review_item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail=f"ReviewItem '{review_item_id}' not found")

    suggested = item.suggested_value or {}

    if body.status == "approved":
        final_value = suggested
    elif body.status == "rejected":
        final_value = {
            "semantic_type": "GENERIC",
            "privacy_class": "INTERNAL",
            "ip_class": "INTERNAL",
            "pii": False, "pci": False, "phi": False,
        }
    else:  # overridden
        final_value = {
            "semantic_type": body.final_semantic_type or suggested.get("semantic_type"),
            "privacy_class": body.final_privacy_class or suggested.get("privacy_class"),
            "ip_class":      body.final_ip_class      or suggested.get("ip_class"),
            "pii": suggested.get("pii", False),
            "pci": suggested.get("pci", False),
            "phi": suggested.get("phi", False),
        }

    # Apply the classification update
    await store.update_field_classification(
        field_id=item.field_id,
        semantic_type=final_value.get("semantic_type"),
        privacy_class=final_value.get("privacy_class"),
        ip_class=final_value.get("ip_class"),
        pii=final_value.get("pii", False),
        pci=final_value.get("pci", False),
        phi=final_value.get("phi", False),
    )

    # Resolve review item
    resolved_item = await store.resolve_review_item(
        review_item_id=review_item_id,
        status=body.status,
        final_value=final_value,
    )

    await store.append_event(
        event_type="review_resolved",
        entity_type="field",
        entity_id=item.field_id,
        details={"status": body.status, "review_item_id": review_item_id},
    )

    return {
        "id":           resolved_item.id,
        "status":       resolved_item.status,
        "final_value":  final_value,
        "resolved_at":  resolved_item.resolved_at.isoformat() if resolved_item.resolved_at else None,
    }


@router.get("/{connector_id}")
async def privacy_summary(connector_id: str, store=Depends(get_store)) -> dict:
    """
    Return a privacy breakdown for a database:
    counts by privacy_class, pii/pci/phi flags, and top HIGHLY_SENSITIVE fields.
    """
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    return await _build_privacy_summary(store, db.id, connector_id)


@router.get("/{connector_id}/{schema}")
async def privacy_summary_schema(
    connector_id: str, schema: str, store=Depends(get_store)
) -> dict:
    """Return privacy breakdown scoped to one schema."""
    dbs = await store.list_databases()
    db = next((d for d in dbs if d.connector_id == connector_id), None)
    if db is None:
        raise HTTPException(status_code=404, detail=f"Database '{connector_id}' not found")

    schemas = await store.list_schemas(db.id)
    schema_entry = next((s for s in schemas if s.name == schema), None)
    if schema_entry is None:
        raise HTTPException(status_code=404, detail=f"Schema '{schema}' not found")

    all_fields = []
    tables = await store.list_tables(schema_entry.id)
    for t in tables:
        fields = await store.list_fields(t.id)
        all_fields.extend(fields)

    return _field_privacy_stats(connector_id, all_fields, schema=schema)


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _build_privacy_summary(store, database_id: str, connector_id: str) -> dict:
    all_fields = []
    schemas = await store.list_schemas(database_id)
    for schema_entry in schemas:
        tables = await store.list_tables(schema_entry.id)
        for t in tables:
            fields = await store.list_fields(t.id)
            all_fields.extend(fields)

    return _field_privacy_stats(connector_id, all_fields)


def _field_privacy_stats(connector_id: str, fields: list, schema: str | None = None) -> dict:
    from collections import Counter

    privacy_counts = Counter(f.privacy_class or "UNKNOWN" for f in fields)
    total = len(fields)

    highly_sensitive = [
        {
            "id":            f.id,
            "name":          f.name,
            "semantic_type": f.semantic_type,
            "privacy_class": f.privacy_class,
            "pii":           f.pii,
            "pci":           f.pci,
            "phi":           f.phi,
        }
        for f in fields
        if f.privacy_class == "HIGHLY_SENSITIVE"
    ][:20]   # cap at 20 for response size

    return {
        "connector_id":         connector_id,
        "schema":               schema,
        "total_fields":         total,
        "pii_fields":           sum(1 for f in fields if f.pii),
        "pci_fields":           sum(1 for f in fields if f.pci),
        "phi_fields":           sum(1 for f in fields if f.phi),
        "privacy_class_counts": dict(privacy_counts),
        "highly_sensitive":     highly_sensitive,
    }
