"""
Agent tools — thin service wrappers exposed to the LLM.

Each tool is an async function with a Pydantic input schema.
Tools are registered with the OrchestratorGraph's LLM call so the model
can invoke them when it needs fine-grained control over the pipeline.

The agent tools here are SEPARATE from the MCP tools in datamind_mcp/
(see docs/AGENT_TOOLS_AND_MCP.md for the full picture).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Coroutine

from agents.context import AgentContext
from services.types import ScanTarget


@dataclass
class ToolDef:
    """Lightweight tool descriptor — name, description, input schema, executor."""
    name: str
    description: str
    input_schema: dict          # JSON Schema for the input
    executor: Callable[..., Coroutine[Any, Any, Any]]


def build_tools(ctx: AgentContext) -> list[ToolDef]:
    """
    Construct all agent tools bound to the given AgentContext.
    Returns a list of ToolDef objects ready to register with a graph.
    """

    # ── scan_schema ───────────────────────────────────────────────────────────
    async def scan_schema(connector_id: str, schema: str | None = None, table: str | None = None) -> dict:
        """Scan a database schema and persist metadata to the catalog."""
        result = await ctx.scan_service.scan(
            ScanTarget(connector_id=connector_id, schema=schema, table=table)
        )
        return {
            "connector_id":    result.connector_id,
            "database_name":   result.database_name,
            "schemas_scanned": result.schemas_scanned,
            "tables_scanned":  result.tables_scanned,
            "fields_scanned":  result.fields_scanned,
            "has_diff":        result.has_diff,
            "diff_summary":    result.diff_summary,
        }

    # ── sample_field_values ───────────────────────────────────────────────────
    async def sample_field_values(
        connector_id: str, schema: str, table: str, field: str, n: int = 20
    ) -> list:
        """Sample up to N non-null values from a field for classification."""
        connector = ctx.registry.get(connector_id)
        return await connector.sample_field(schema=schema, table=table, field=field, n=n)

    # ── classify_field ────────────────────────────────────────────────────────
    async def classify_field(
        connector_id: str,
        field_name: str,
        storage_type: str,
        table_name: str,
        schema_name: str,
        tech_definition: str | None = None,
        samples: list | None = None,
    ) -> dict:
        """Classify a single field's semantic type and privacy class."""
        from connectors.types import FieldMeta
        field_meta = FieldMeta(
            name=field_name,
            storage_type=storage_type,
            tech_definition=tech_definition,
        )
        classification = await ctx.classify_service.classify_field(
            field=field_meta,
            table_name=table_name,
            schema_name=schema_name,
            samples=samples,
        )
        return {
            "semantic_type":   classification.semantic_type.value,
            "confidence":      classification.confidence,
            "privacy_class":   classification.privacy_class,
            "ip_class":        classification.ip_class,
            "pii":             classification.pii,
            "pci":             classification.pci,
            "phi":             classification.phi,
            "needs_review":    classification.needs_review(),
        }

    # ── compute_quality_score ─────────────────────────────────────────────────
    async def compute_quality_score(
        connector_id: str, schema: str, table: str, table_id: str
    ) -> dict:
        """Compute and persist quality score for a table."""
        score = await ctx.quality_service.score_table(
            connector_id=connector_id, schema=schema, table=table, table_id=table_id
        )
        return {
            "overall":        score.overall,
            "completeness":   score.dimensions.completeness,
            "uniqueness":     score.dimensions.uniqueness,
            "freshness":      score.dimensions.freshness,
            "row_count":      score.row_count,
            "below_threshold": score.below_threshold,
        }

    # ── lookup_similar_fields ─────────────────────────────────────────────────
    async def lookup_similar_fields(
        field_name: str, semantic_type: str | None = None, top_k: int = 5
    ) -> list[dict]:
        """Search Qdrant for fields with similar names and accepted definitions."""
        results = await ctx.enrich_service.lookup_similar(
            field_name=field_name, semantic_type=semantic_type, top_k=top_k
        )
        return [
            {
                "field_name":          r.field_name,
                "table_name":          r.table_name,
                "business_definition": r.business_definition,
                "semantic_type":       r.semantic_type,
                "score":               r.score,
            }
            for r in results
        ]

    # ── generate_definition ───────────────────────────────────────────────────
    async def generate_definition(
        connector_id: str,
        field_id: str,
        field_name: str,
        storage_type: str,
        table_name: str,
        schema_name: str,
        database_name: str,
        tech_definition: str | None = None,
        semantic_type: str | None = None,
    ) -> dict:
        """Generate a business definition using LLM + RAG context."""
        from connectors.types import FieldMeta
        field_meta = FieldMeta(
            name=field_name,
            storage_type=storage_type,
            tech_definition=tech_definition,
        )
        defn = await ctx.enrich_service.generate_definition(
            field=field_meta,
            table_name=table_name,
            schema_name=schema_name,
            database_name=database_name,
            field_id=field_id,
            semantic_type=semantic_type,
            connector_id=connector_id,
        )
        return {
            "field_id":             defn.field_id,
            "business_definition":  defn.business_definition,
            "definition_source":    defn.definition_source,
            "confidence":           defn.confidence,
            "rag_context_count":    len(defn.rag_context),
        }

    # ── flag_for_review ───────────────────────────────────────────────────────
    async def flag_for_review(
        field_id: str,
        review_type: str,
        reason: str,
        suggested_value: dict | None = None,
    ) -> dict:
        """Create a HitL review item for a field."""
        item = await ctx.store.create_review_item(
            field_id=field_id,
            review_type=review_type,
            suggested_value=suggested_value,
        )
        await ctx.store.append_event(
            event_type="review_requested",
            entity_type="field",
            entity_id=field_id,
            details={"reason": reason, "review_type": review_type},
        )
        return {"review_item_id": item.id, "status": item.status}

    # ── save_catalog_entry ────────────────────────────────────────────────────
    async def save_catalog_entry(
        field_id: str,
        semantic_type: str | None = None,
        privacy_class: str | None = None,
        business_definition: str | None = None,
        definition_source: str | None = None,
    ) -> dict:
        """Persist classification or definition updates to the catalog."""
        if semantic_type or privacy_class:
            await ctx.store.update_field_classification(
                field_id=field_id,
                semantic_type=semantic_type,
                privacy_class=privacy_class,
                ip_class=None,
                pii=False,
                pci=False,
                phi=False,
            )
        if business_definition and definition_source:
            await ctx.store.update_field_definition(
                field_id=field_id,
                business_definition=business_definition,
                definition_source=definition_source,
            )
        return {"field_id": field_id, "updated": True}

    # ── Tool registry ─────────────────────────────────────────────────────────
    return [
        ToolDef(
            name="scan_schema",
            description="Scan a database schema and persist metadata to the catalog.",
            input_schema={
                "type": "object",
                "properties": {
                    "connector_id": {"type": "string"},
                    "schema": {"type": "string"},
                    "table": {"type": "string"},
                },
                "required": ["connector_id"],
            },
            executor=scan_schema,
        ),
        ToolDef(
            name="sample_field_values",
            description="Sample up to N non-null values from a field for classification.",
            input_schema={
                "type": "object",
                "properties": {
                    "connector_id": {"type": "string"},
                    "schema": {"type": "string"},
                    "table": {"type": "string"},
                    "field": {"type": "string"},
                    "n": {"type": "integer", "default": 20},
                },
                "required": ["connector_id", "schema", "table", "field"],
            },
            executor=sample_field_values,
        ),
        ToolDef(
            name="classify_field",
            description="Classify a field's semantic type (EMAIL, SSN, etc.) and privacy class.",
            input_schema={
                "type": "object",
                "properties": {
                    "connector_id": {"type": "string"},
                    "field_name": {"type": "string"},
                    "storage_type": {"type": "string"},
                    "table_name": {"type": "string"},
                    "schema_name": {"type": "string"},
                    "tech_definition": {"type": "string"},
                    "samples": {"type": "array"},
                },
                "required": ["connector_id", "field_name", "storage_type", "table_name", "schema_name"],
            },
            executor=classify_field,
        ),
        ToolDef(
            name="compute_quality_score",
            description="Compute completeness/uniqueness/freshness quality score for a table.",
            input_schema={
                "type": "object",
                "properties": {
                    "connector_id": {"type": "string"},
                    "schema": {"type": "string"},
                    "table": {"type": "string"},
                    "table_id": {"type": "string"},
                },
                "required": ["connector_id", "schema", "table", "table_id"],
            },
            executor=compute_quality_score,
        ),
        ToolDef(
            name="lookup_similar_fields",
            description="Search for similar field definitions in the vector store (RAG).",
            input_schema={
                "type": "object",
                "properties": {
                    "field_name": {"type": "string"},
                    "semantic_type": {"type": "string"},
                    "top_k": {"type": "integer", "default": 5},
                },
                "required": ["field_name"],
            },
            executor=lookup_similar_fields,
        ),
        ToolDef(
            name="generate_definition",
            description="Generate a business definition for a field using LLM + RAG.",
            input_schema={
                "type": "object",
                "properties": {
                    "connector_id": {"type": "string"},
                    "field_id": {"type": "string"},
                    "field_name": {"type": "string"},
                    "storage_type": {"type": "string"},
                    "table_name": {"type": "string"},
                    "schema_name": {"type": "string"},
                    "database_name": {"type": "string"},
                    "tech_definition": {"type": "string"},
                    "semantic_type": {"type": "string"},
                },
                "required": ["connector_id", "field_id", "field_name", "storage_type",
                             "table_name", "schema_name", "database_name"],
            },
            executor=generate_definition,
        ),
        ToolDef(
            name="flag_for_review",
            description="Create a HitL review item for HIGHLY_SENSITIVE or PHI fields.",
            input_schema={
                "type": "object",
                "properties": {
                    "field_id": {"type": "string"},
                    "review_type": {"type": "string", "enum": ["classification", "definition"]},
                    "reason": {"type": "string"},
                    "suggested_value": {"type": "object"},
                },
                "required": ["field_id", "review_type", "reason"],
            },
            executor=flag_for_review,
        ),
        ToolDef(
            name="save_catalog_entry",
            description="Persist classification or definition updates to the catalog.",
            input_schema={
                "type": "object",
                "properties": {
                    "field_id": {"type": "string"},
                    "semantic_type": {"type": "string"},
                    "privacy_class": {"type": "string"},
                    "business_definition": {"type": "string"},
                    "definition_source": {"type": "string"},
                },
                "required": ["field_id"],
            },
            executor=save_catalog_entry,
        ),
    ]
