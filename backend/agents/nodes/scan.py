"""
Scan graph nodes.

ScanNode         — introspects schema via connector, persists catalog entries
DiffNode         — logs schema evolution diff if present
"""

from __future__ import annotations

from agents.context import AgentContext
from agents.state import AgentState, progress_event
from logger import get_logger
from services.types import ScanTarget

logger = get_logger(__name__)


def make_scan_node(ctx: AgentContext):
    async def scan_node(state: AgentState) -> dict:
        target_dict = state.get("target", {})
        target = ScanTarget(
            connector_id=state["connector_id"],
            schema=target_dict.get("schema"),
            table=target_dict.get("table"),
            database=target_dict.get("database"),
        )

        logger.info("scan_node: starting", connector=target.connector_id)
        result = await ctx.scan_service.scan(target)

        event = progress_event(
            step="scan",
            message=(
                f"Scanned {result.schemas_scanned} schema(s), "
                f"{result.tables_scanned} table(s), "
                f"{result.fields_scanned} field(s)"
            ),
            data={
                "schemas_scanned": result.schemas_scanned,
                "tables_scanned":  result.tables_scanned,
                "fields_scanned":  result.fields_scanned,
                "has_diff":        result.has_diff,
            },
        )

        return {
            "scan_results": [
                {
                    "connector_id":    result.connector_id,
                    "database_name":   result.database_name,
                    "database_id":     result.database_id,
                    "schemas_scanned": result.schemas_scanned,
                    "tables_scanned":  result.tables_scanned,
                    "fields_scanned":  result.fields_scanned,
                    "new_snapshot_id": result.new_snapshot_id,
                    "has_diff":        result.has_diff,
                    "diff_summary":    result.diff_summary,
                }
            ],
            "events": [event],
            "completed_steps": ["scan"],
        }

    return scan_node


def make_diff_node(ctx: AgentContext):
    async def diff_node(state: AgentState) -> dict:
        scan_results = state.get("scan_results", [])
        if not scan_results:
            return {"events": [progress_event("diff", "No scan results — skipping diff")]}

        latest = scan_results[-1]
        if not latest.get("has_diff"):
            return {
                "events": [progress_event("diff", "No schema changes detected")],
                "completed_steps": ["diff"],
            }

        diff = latest.get("diff_summary", {})
        msg = (
            f"Schema changes: "
            f"+{diff.get('added_tables', 0)} tables, "
            f"-{diff.get('removed_tables', 0)} tables, "
            f"+{diff.get('added_fields', 0)} fields, "
            f"-{diff.get('removed_fields', 0)} fields"
        )
        logger.info("diff_node: changes detected", **diff)
        return {
            "events": [progress_event("diff", msg, data=diff)],
            "completed_steps": ["diff"],
        }

    return diff_node
