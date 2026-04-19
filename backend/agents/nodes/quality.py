"""
Quality graph node.

QualityNode  — computes completeness/uniqueness/freshness scores for every
               table in the scan results and persists them to the catalog.
"""

from __future__ import annotations

from agents.context import AgentContext
from agents.state import AgentState, progress_event
from logger import get_logger

logger = get_logger(__name__)


def make_quality_node(ctx: AgentContext):
    async def quality_node(state: AgentState) -> dict:
        scan_results = state.get("scan_results", [])
        if not scan_results:
            return {
                "events": [progress_event("quality", "No scan results — skipping quality scoring")],
                "completed_steps": ["quality"],
            }

        latest_scan = scan_results[-1]
        connector_id = latest_scan["connector_id"]

        db_entry = await ctx.store.get_database(
            connector_id=connector_id,
            name=latest_scan["database_name"],
        )
        if db_entry is None:
            return {
                "events": [progress_event("quality", "Database entry not found — skipping")],
                "completed_steps": ["quality"],
            }

        schemas = await ctx.store.list_schemas(db_entry.id)
        all_scores: list[dict] = []
        below_threshold: list[str] = []

        for schema_entry in schemas:
            tables = await ctx.store.list_tables(schema_entry.id)
            for table_entry in tables:
                try:
                    score = await ctx.quality_service.score_table(
                        connector_id=connector_id,
                        schema=schema_entry.name or "",
                        table=table_entry.name,
                        table_id=table_entry.id,
                    )
                    all_scores.append({
                        "table":         table_entry.name,
                        "schema":        schema_entry.name,
                        "overall":       score.overall,
                        "completeness":  score.dimensions.completeness,
                        "uniqueness":    score.dimensions.uniqueness,
                        "freshness":     score.dimensions.freshness,
                        "row_count":     score.row_count,
                        "below_threshold": score.below_threshold,
                    })
                    if score.below_threshold:
                        below_threshold.append(f"{schema_entry.name}.{table_entry.name}")
                except Exception as exc:
                    logger.warning(
                        "quality_node: scoring failed",
                        schema=schema_entry.name,
                        table=table_entry.name,
                        error=str(exc),
                    )

        avg_score = (
            sum(s["overall"] for s in all_scores) / len(all_scores)
            if all_scores else 0.0
        )

        logger.info(
            "quality_node: complete",
            tables=len(all_scores),
            avg_score=round(avg_score, 3),
            below_threshold=len(below_threshold),
        )

        event = progress_event(
            step="quality",
            message=(
                f"Scored {len(all_scores)} table(s); avg score {avg_score:.2f}; "
                f"{len(below_threshold)} below threshold"
            ),
            data={"avg_score": round(avg_score, 3), "below_threshold_count": len(below_threshold)},
        )

        return {
            "quality_scores": all_scores,
            "events": [event],
            "completed_steps": ["quality"],
        }

    return quality_node
