"""
CatalogEvent convenience helpers.

Thin wrappers around CatalogStore.append_event() so agent nodes
can emit structured events without knowing the full EventType list.

Usage:
    from catalog.events import emit
    await emit.scan_started(store, connector_id="bq_prod", database_name="my_project")
"""

from __future__ import annotations

from catalog.models import CatalogEvent, EventType
from catalog.store import CatalogStore


class _Emitter:
    """Namespace for typed event emission methods."""

    # ── Scan ──────────────────────────────────────────────────────────────────

    async def scan_started(
        self,
        store: CatalogStore,
        connector_id: str,
        database_name: str,
        schema_name: str | None = None,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.SCAN_STARTED,
            entity_type="database",
            connector_id=connector_id,
            details={"database": database_name, "schema": schema_name},
        )

    async def scan_completed(
        self,
        store: CatalogStore,
        connector_id: str,
        database_id: str,
        table_count: int,
        field_count: int,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.SCAN_COMPLETED,
            entity_type="database",
            entity_id=database_id,
            connector_id=connector_id,
            details={"table_count": table_count, "field_count": field_count},
        )

    async def schema_diff_detected(
        self,
        store: CatalogStore,
        connector_id: str,
        diff_summary: dict,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.SCHEMA_DIFF_DETECTED,
            entity_type="database",
            connector_id=connector_id,
            details=diff_summary,
        )

    # ── Classification ────────────────────────────────────────────────────────

    async def field_classified(
        self,
        store: CatalogStore,
        connector_id: str,
        field_id: str,
        semantic_type: str | None,
        privacy_class: str | None,
        confidence: float | None,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.FIELD_CLASSIFIED,
            entity_type="field",
            entity_id=field_id,
            connector_id=connector_id,
            details={
                "semantic_type": semantic_type,
                "privacy_class": privacy_class,
                "confidence": confidence,
            },
        )

    # ── Quality ───────────────────────────────────────────────────────────────

    async def quality_scored(
        self,
        store: CatalogStore,
        connector_id: str,
        table_id: str,
        quality_score: float,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.QUALITY_SCORED,
            entity_type="table",
            entity_id=table_id,
            connector_id=connector_id,
            details={"quality_score": quality_score},
        )

    # ── Definitions ───────────────────────────────────────────────────────────

    async def definition_generated(
        self,
        store: CatalogStore,
        connector_id: str,
        field_id: str,
        definition_source: str,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.DEFINITION_GENERATED,
            entity_type="field",
            entity_id=field_id,
            connector_id=connector_id,
            details={"definition_source": definition_source},
        )

    async def definition_accepted(
        self,
        store: CatalogStore,
        connector_id: str,
        field_id: str,
        definition_source: str,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.DEFINITION_ACCEPTED,
            entity_type="field",
            entity_id=field_id,
            connector_id=connector_id,
            details={"definition_source": definition_source},
        )

    async def user_override(
        self,
        store: CatalogStore,
        field_id: str,
        field_name: str,
        old_value: dict,
        new_value: dict,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.USER_OVERRIDE,
            entity_type="field",
            entity_id=field_id,
            details={"field_name": field_name, "old": old_value, "new": new_value},
        )

    # ── Review / HitL ─────────────────────────────────────────────────────────

    async def review_requested(
        self,
        store: CatalogStore,
        field_id: str,
        review_type: str,
        reason: str,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.REVIEW_REQUESTED,
            entity_type="field",
            entity_id=field_id,
            details={"review_type": review_type, "reason": reason},
        )

    async def review_resolved(
        self,
        store: CatalogStore,
        field_id: str,
        review_item_id: str,
        status: str,
    ) -> CatalogEvent:
        return await store.append_event(
            event_type=EventType.REVIEW_RESOLVED,
            entity_type="field",
            entity_id=field_id,
            details={"review_item_id": review_item_id, "status": status},
        )


# Module-level singleton — `from catalog.events import emit`
emit = _Emitter()
