"""
Enrich graph nodes.

RAGLookupNode        — searches Qdrant for similar definitions (context gathering)
GenerateNode         — calls LLM to generate definitions for unenriched fields
AwaitReviewNode      — HitL interrupt: surface suggestions, wait for accept/edit/reject
SaveDefinitionNode   — accepts definitions, persists to PostgreSQL + Qdrant
"""

from __future__ import annotations

from agents.context import AgentContext
from agents.state import AgentState, progress_event
from logger import get_logger

logger = get_logger(__name__)


def make_rag_lookup_node(ctx: AgentContext):
    async def rag_lookup_node(state: AgentState) -> dict:
        """Ensure Qdrant collection exists and seed tech_definitions if available."""
        scan_results = state.get("scan_results", [])
        if not scan_results:
            return {
                "events": [progress_event("rag_lookup", "No scan results — skipping RAG seeding")],
                "completed_steps": ["rag_lookup"],
            }

        latest_scan = scan_results[-1]
        connector_id = latest_scan["connector_id"]
        database_name = latest_scan["database_name"]

        db_entry = await ctx.store.get_database(
            connector_id=connector_id, name=database_name
        )
        if db_entry is None:
            return {
                "events": [progress_event("rag_lookup", "Database not found — skipping")],
                "completed_steps": ["rag_lookup"],
            }

        seeded = await ctx.enrich_service.seed_tech_definitions(
            connector_id=connector_id,
            database_id=db_entry.id,
            database_name=database_name,
        )

        event = progress_event(
            step="rag_lookup",
            message=f"Seeded {seeded} tech_definition(s) into Qdrant for RAG context",
            data={"seeded": seeded},
        )
        return {
            "events": [event],
            "completed_steps": ["rag_lookup"],
        }

    return rag_lookup_node


def make_generate_node(ctx: AgentContext):
    async def generate_node(state: AgentState) -> dict:
        """Generate business definitions for all fields without one."""
        scan_results = state.get("scan_results", [])
        if not scan_results:
            return {
                "events": [progress_event("generate", "No scan results — skipping generation")],
                "completed_steps": ["generate"],
            }

        latest_scan = scan_results[-1]
        connector_id = latest_scan["connector_id"]
        database_name = latest_scan["database_name"]

        db_entry = await ctx.store.get_database(
            connector_id=connector_id, name=database_name
        )
        if db_entry is None:
            return {
                "events": [progress_event("generate", "Database not found — skipping")],
                "completed_steps": ["generate"],
            }

        definitions = await ctx.enrich_service.bootstrap(
            connector_id=connector_id,
            database_id=db_entry.id,
            database_name=database_name,
        )

        def_dicts = [
            {
                "field_id":            d.field_id,
                "field_name":          d.field_name,
                "business_definition": d.business_definition,
                "definition_source":   d.definition_source,
                "confidence":          d.confidence,
                "rag_context_count":   len(d.rag_context),
            }
            for d in definitions
        ]

        logger.info("generate_node: complete", definitions=len(definitions))
        event = progress_event(
            step="generate",
            message=f"Generated {len(definitions)} definition(s) — awaiting review",
            data={"count": len(definitions)},
        )
        return {
            "definitions": def_dicts,
            "events": [event],
            "completed_steps": ["generate"],
        }

    return generate_node


def make_await_review_node(ctx: AgentContext):
    async def await_review_node(state: AgentState) -> dict:
        """
        Interrupt the graph to let users review generated definitions.
        Resume with `review_responses` set in state to proceed to save.
        """
        definitions = state.get("definitions", [])
        pending_defs = [d for d in definitions if "business_definition" in d]

        if not pending_defs:
            return {
                "events": [progress_event("await_review", "No definitions pending review")],
                "completed_steps": ["await_review"],
            }

        # HitL interrupt — pauses graph until caller resumes
        try:
            from langgraph.types import interrupt
            interrupt({"pending_definitions": pending_defs})
        except ImportError:
            logger.warning("langgraph not installed — definition review interrupt skipped")

        return {
            "events": [
                progress_event(
                    "await_review",
                    f"{len(pending_defs)} definition(s) ready for review",
                    data={"count": len(pending_defs)},
                )
            ],
            "completed_steps": ["await_review"],
        }

    return await_review_node


def make_save_definition_node(ctx: AgentContext):
    async def save_definition_node(state: AgentState) -> dict:
        """
        Auto-accept definitions that meet confidence threshold.
        Definitions below threshold remain pending until user approves via portal.
        """
        from config import get_settings
        from services.types import Definition

        settings = get_settings()
        threshold = settings.classification_confidence_threshold

        scan_results = state.get("scan_results", [])
        latest_scan = scan_results[-1] if scan_results else {}
        connector_id = latest_scan.get("connector_id", "")
        database_name = latest_scan.get("database_name", "")

        definitions = state.get("definitions", [])
        review_responses = state.get("review_responses", [])

        # Build lookup: field_id → user response (if any)
        responses_by_field = {r["field_id"]: r for r in review_responses}

        saved = 0
        for def_dict in definitions:
            field_id = def_dict.get("field_id", "")
            confidence = def_dict.get("confidence", 0.0)
            response = responses_by_field.get(field_id)

            # Accept if: user approved, or confidence ≥ threshold
            should_accept = response is not None or confidence >= threshold
            if not should_accept:
                continue

            # Use user-edited definition if provided, otherwise generated
            business_definition = (
                response.get("business_definition", def_dict["business_definition"])
                if response
                else def_dict["business_definition"]
            )

            field_entry = await ctx.store.get_field(field_id)
            if field_entry is None:
                continue

            table_entry = None
            schema_entry = None
            try:
                tables = await ctx.store.list_tables(field_entry.table_id)
            except Exception:
                tables = []

            definition = Definition(
                field_id=field_id,
                field_name=def_dict["field_name"],
                table_name="",          # resolved best-effort
                schema_name="",
                business_definition=business_definition,
                definition_source=def_dict.get("definition_source", "llm"),
                confidence=confidence,
            )

            try:
                await ctx.enrich_service.accept_definition(
                    definition=definition,
                    connector_id=connector_id,
                    table_id=field_entry.table_id,
                    schema_id="",
                    database_name=database_name,
                    schema_name="",
                )
                saved += 1
            except Exception as exc:
                logger.warning("save_definition_node: accept failed", field_id=field_id, error=str(exc))

        logger.info("save_definition_node: complete", saved=saved)
        event = progress_event(
            step="save_definitions",
            message=f"Saved {saved} definition(s) to catalog and Qdrant",
            data={"saved": saved},
        )
        return {
            "events": [event],
            "completed_steps": ["save_definitions"],
        }

    return save_definition_node
