"""
Classify graph nodes.

ClassifyNode     — runs CompositeClassifier across all fields in scan results
FlagReviewNode   — interrupts graph for HIGHLY_SENSITIVE / PHI fields requiring HitL
"""

from __future__ import annotations

from agents.context import AgentContext
from agents.state import AgentState, progress_event
from logger import get_logger

logger = get_logger(__name__)


def make_classify_node(ctx: AgentContext):
    async def classify_node(state: AgentState) -> dict:
        scan_results = state.get("scan_results", [])
        if not scan_results:
            return {
                "events": [progress_event("classify", "No scan results to classify")],
                "completed_steps": ["classify"],
            }

        latest_scan = scan_results[-1]
        connector_id = latest_scan["connector_id"]
        database_id  = latest_scan["database_id"]

        # Load all tables for the scanned database
        db_entry = await ctx.store.get_database(
            connector_id=connector_id,
            name=latest_scan["database_name"],
        )
        if db_entry is None:
            return {
                "events": [progress_event("classify", "Database entry not found — skipping")],
                "completed_steps": ["classify"],
            }

        schemas = await ctx.store.list_schemas(db_entry.id)
        all_classifications: list[dict] = []
        total_fields = 0
        pending_review_count = 0

        for schema_entry in schemas:
            tables = await ctx.store.list_tables(schema_entry.id)
            for table_entry in tables:
                # Re-describe table via connector to get FieldMeta
                connector = ctx.registry.get(connector_id)
                try:
                    table_schema = await connector.describe_table(
                        schema=schema_entry.name or "",
                        table=table_entry.name,
                    )
                except Exception as exc:
                    logger.warning(
                        "classify_node: describe_table failed",
                        schema=schema_entry.name,
                        table=table_entry.name,
                        error=str(exc),
                    )
                    continue

                results = await ctx.classify_service.classify_table(
                    connector_id=connector_id,
                    table_schema=table_schema,
                    table_id=table_entry.id,
                )
                for field_meta, classification in results:
                    total_fields += 1
                    all_classifications.append({
                        "field_name":    field_meta.name,
                        "table_name":    table_entry.name,
                        "semantic_type": classification.semantic_type.value,
                        "privacy_class": classification.privacy_class,
                        "confidence":    classification.confidence,
                        "pii":           classification.pii,
                        "pci":           classification.pci,
                        "phi":           classification.phi,
                        "needs_review":  classification.needs_review(),
                    })
                    if classification.needs_review():
                        pending_review_count += 1

        logger.info(
            "classify_node: complete",
            connector=connector_id,
            fields=total_fields,
            pending_reviews=pending_review_count,
        )

        event = progress_event(
            step="classify",
            message=f"Classified {total_fields} fields; {pending_review_count} need review",
            data={"total_fields": total_fields, "pending_reviews": pending_review_count},
        )

        return {
            "classifications": all_classifications,
            "events": [event],
            "completed_steps": ["classify"],
        }

    return classify_node


def make_flag_review_node(ctx: AgentContext):
    async def flag_review_node(state: AgentState) -> dict:
        """
        Check for pending HitL reviews and surface them as a progress event.

        Non-blocking — the pipeline continues regardless. Review items are
        written to catalog_review_item and can be resolved at any time via
        the REST API, Streamlit UI, or MCP tool list_pending_reviews.
        """
        pending = await ctx.store.get_pending_reviews(review_type="classification")
        if not pending:
            return {
                "events": [progress_event("flag_review", "No pending reviews — continuing")],
                "completed_steps": ["flag_review"],
            }

        review_items = [
            {
                "id":              item.id,
                "field_id":        item.field_id,
                "review_type":     item.review_type,
                "suggested_value": item.suggested_value,
            }
            for item in pending
        ]

        logger.info(
            "flag_review_node: reviews flagged — pipeline continues",
            count=len(review_items),
        )

        return {
            "pending_reviews": review_items,
            "events": [
                progress_event(
                    "flag_review",
                    f"{len(review_items)} field(s) flagged for review — "
                    "pipeline continuing. Resolve via Privacy tab or GET /privacy/review.",
                    data={"pending_review_count": len(review_items)},
                )
            ],
            "completed_steps": ["flag_review"],
        }

    return flag_review_node
