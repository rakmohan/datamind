"""
DataMind MCP server — exposes catalog intelligence as MCP tools.

Tools
-----
list_databases          — list all scanned databases
list_tables             — list all tables in a database (optionally filtered by schema)
get_field_detail        — full field metadata, classification, and definitions
search_definitions      — semantic search over accepted business definitions
get_privacy_summary     — PII/PCI/PHI counts and HIGHLY_SENSITIVE fields for a database
get_quality_scores      — quality scores for all tables in a database or schema
scan_database           — trigger an async schema scan for a connector
generate_definitions    — bootstrap LLM business definitions for unenriched fields

Run directly:
    python -m datamind_mcp.server

Or via main.py startup (launched in a background thread).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

try:
    from mcp.server.fastmcp import FastMCP
    _HAS_FASTMCP = True
except ImportError:
    _HAS_FASTMCP = False


def _require_fastmcp() -> None:
    if not _HAS_FASTMCP:
        raise ImportError(
            "mcp package not installed. Run: pip install mcp"
        )


# ── Lazy AgentContext ──────────────────────────────────────────────────────────

_ctx = None


def _get_ctx():
    global _ctx
    if _ctx is None:
        from agents.context import AgentContext
        _ctx = AgentContext.build()
    return _ctx


# ── Server factory ─────────────────────────────────────────────────────────────

def create_mcp_server(host: str = "0.0.0.0", port: int = 8011) -> "FastMCP":
    """Build and return the FastMCP server with all DataMind tools registered."""
    _require_fastmcp()

    mcp = FastMCP(
        name="datamind",
        instructions=(
            "DataMind — agentic data intelligence platform. "
            "Query the enriched data catalog: schemas, fields, privacy classifications, "
            "quality scores, and business definitions."
        ),
        host=host,
        port=port,
    )

    # ── Tool: list_databases ──────────────────────────────────────────────────

    @mcp.tool()
    async def list_databases() -> list[dict]:
        """
        List all databases (connectors) that have been scanned into the DataMind catalog.

        Returns a list with connector_id, database name, and type for each scanned source.
        Use the connector_id value as an argument to other tools.
        """
        ctx = _get_ctx()
        dbs = await ctx.store.list_databases()
        return [
            {
                "connector_id": db.connector_id,
                "name":         db.name,
                "db_type":      db.db_type,
                "id":           db.id,
            }
            for db in dbs
        ]

    # ── Tool: list_tables ────────────────────────────────────────────────────

    @mcp.tool()
    async def list_tables(connector_id: str, schema: str | None = None) -> list[dict]:
        """
        List tables in a scanned database.

        Args:
            connector_id: The connector/database identifier (from list_databases).
            schema: Optional schema name to filter results. If omitted, returns
                    tables from all schemas.

        Returns table names, row counts, quality scores, and last-scanned timestamps.
        """
        ctx = _get_ctx()
        dbs = await ctx.store.list_databases()
        db = next((d for d in dbs if d.connector_id == connector_id), None)
        if db is None:
            return [{"error": f"Database '{connector_id}' not found"}]

        schemas = await ctx.store.list_schemas(db.id)
        if schema:
            schemas = [s for s in schemas if s.name == schema]

        result = []
        for s in schemas:
            tables = await ctx.store.list_tables(s.id)
            for t in tables:
                result.append({
                    "schema":          s.name,
                    "table":           t.name,
                    "row_count":       t.row_count,
                    "quality_score":   t.quality_score,
                    "description":     t.description,
                    "last_scanned_at": t.last_scanned_at.isoformat() if t.last_scanned_at else None,
                })
        return result

    # ── Tool: get_field_detail ────────────────────────────────────────────────

    @mcp.tool()
    async def get_field_detail(
        connector_id: str,
        schema: str,
        table: str,
        field: str,
    ) -> dict:
        """
        Return full metadata for a single catalog field.

        Includes storage type, semantic type, privacy/IP classification,
        PII/PCI/PHI flags, tech definition, business definition, and quality score.

        Args:
            connector_id: The connector/database identifier.
            schema: Schema name.
            table: Table name.
            field: Field (column) name.
        """
        ctx = _get_ctx()
        dbs = await ctx.store.list_databases()
        db = next((d for d in dbs if d.connector_id == connector_id), None)
        if db is None:
            return {"error": f"Database '{connector_id}' not found"}

        schemas = await ctx.store.list_schemas(db.id)
        schema_entry = next((s for s in schemas if s.name == schema), None)
        if schema_entry is None:
            return {"error": f"Schema '{schema}' not found"}

        tables = await ctx.store.list_tables(schema_entry.id)
        table_entry = next((t for t in tables if t.name == table), None)
        if table_entry is None:
            return {"error": f"Table '{table}' not found"}

        fields = await ctx.store.list_fields(table_entry.id)
        f = next((fld for fld in fields if fld.name == field), None)
        if f is None:
            return {"error": f"Field '{field}' not found"}

        return {
            "id":                        f.id,
            "name":                      f.name,
            "storage_type":              f.storage_type,
            "semantic_type":             f.semantic_type,
            "privacy_class":             f.privacy_class,
            "ip_class":                  f.ip_class,
            "pii":                       f.pii,
            "pci":                       f.pci,
            "phi":                       f.phi,
            "classification_confidence": f.classification_confidence,
            "is_primary_key":            f.is_primary_key,
            "is_foreign_key":            f.is_foreign_key,
            "is_nullable":               f.is_nullable,
            "tech_definition":           f.tech_definition,
            "business_definition":       f.business_definition,
            "definition_source":         f.definition_source,
            "quality_score":             f.quality_score,
            "qdrant_indexed":            f.qdrant_indexed,
        }

    # ── Tool: search_definitions ──────────────────────────────────────────────

    @mcp.tool()
    async def search_definitions(
        query: str,
        semantic_type: str | None = None,
        top_k: int = 5,
    ) -> list[dict]:
        """
        Semantic search over accepted business definitions in the DataMind catalog.

        Use this to discover what a field means, find similar fields across databases,
        or look up how a concept is defined in the organisation's data.

        Args:
            query: Natural language query — field name or description keywords.
            semantic_type: Optional filter by semantic type (e.g. "EMAIL", "CURRENCY_AMOUNT").
            top_k: Number of results to return (default 5, max 20).

        Returns matching fields with their business definitions, similarity scores,
        and source database/table context.
        """
        ctx = _get_ctx()
        results = await ctx.enrich_service.lookup_similar(
            field_name=query,
            semantic_type=semantic_type,
            top_k=min(top_k, 20),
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

    # ── Tool: get_privacy_summary ─────────────────────────────────────────────

    @mcp.tool()
    async def get_privacy_summary(
        connector_id: str,
        schema: str | None = None,
    ) -> dict:
        """
        Return a privacy and sensitivity summary for a database or schema.

        Reports counts by privacy class (PUBLIC/INTERNAL/SENSITIVE/HIGHLY_SENSITIVE),
        total PII/PCI/PHI field counts, and a list of the most sensitive fields.

        Args:
            connector_id: The connector/database identifier.
            schema: Optional — scope to a single schema.
        """
        ctx = _get_ctx()
        from collections import Counter

        dbs = await ctx.store.list_databases()
        db = next((d for d in dbs if d.connector_id == connector_id), None)
        if db is None:
            return {"error": f"Database '{connector_id}' not found"}

        schemas = await ctx.store.list_schemas(db.id)
        if schema:
            schemas = [s for s in schemas if s.name == schema]
            if not schemas:
                return {"error": f"Schema '{schema}' not found"}

        all_fields: list = []
        for s in schemas:
            tables = await ctx.store.list_tables(s.id)
            for t in tables:
                fields = await ctx.store.list_fields(t.id)
                all_fields.extend(fields)

        privacy_counts = Counter(f.privacy_class or "UNKNOWN" for f in all_fields)

        highly_sensitive = [
            {
                "name":          f.name,
                "semantic_type": f.semantic_type,
                "privacy_class": f.privacy_class,
                "pii": f.pii, "pci": f.pci, "phi": f.phi,
            }
            for f in all_fields
            if f.privacy_class == "HIGHLY_SENSITIVE"
        ][:20]

        return {
            "connector_id":         connector_id,
            "schema":               schema,
            "total_fields":         len(all_fields),
            "pii_fields":           sum(1 for f in all_fields if f.pii),
            "pci_fields":           sum(1 for f in all_fields if f.pci),
            "phi_fields":           sum(1 for f in all_fields if f.phi),
            "privacy_class_counts": dict(privacy_counts),
            "highly_sensitive":     highly_sensitive,
        }

    # ── Tool: get_quality_scores ──────────────────────────────────────────────

    @mcp.tool()
    async def get_quality_scores(
        connector_id: str,
        schema: str | None = None,
        below_threshold: float | None = None,
    ) -> list[dict]:
        """
        Return data quality scores for tables in a database.

        Args:
            connector_id: The connector/database identifier.
            schema: Optional — filter to a single schema.
            below_threshold: Optional — return only tables with quality_score below
                             this value (e.g. 0.8 to find tables needing attention).

        Returns table names with overall quality scores and row counts.
        """
        ctx = _get_ctx()
        dbs = await ctx.store.list_databases()
        db = next((d for d in dbs if d.connector_id == connector_id), None)
        if db is None:
            return [{"error": f"Database '{connector_id}' not found"}]

        schemas = await ctx.store.list_schemas(db.id)
        if schema:
            schemas = [s for s in schemas if s.name == schema]

        result = []
        for s in schemas:
            tables = await ctx.store.list_tables(s.id)
            for t in tables:
                score = t.quality_score
                if below_threshold is not None and score is not None and score >= below_threshold:
                    continue
                result.append({
                    "schema":          s.name,
                    "table":           t.name,
                    "quality_score":   score,
                    "row_count":       t.row_count,
                    "last_scanned_at": t.last_scanned_at.isoformat() if t.last_scanned_at else None,
                })

        return sorted(result, key=lambda r: (r["quality_score"] or 0))

    # ── Tool: scan_database ───────────────────────────────────────────────────

    @mcp.tool()
    async def scan_database(
        connector_id: str,
        schema: str | None = None,
        table: str | None = None,
    ) -> dict:
        """
        Trigger a schema scan for a registered connector.

        Scans the connector's metadata and stores/updates the catalog.
        Returns a summary with counts of tables and fields discovered,
        and a diff showing what was added, removed, or changed.

        Args:
            connector_id: The connector/database identifier.
            schema: Optional — restrict scan to a single schema.
            table: Optional — restrict scan to a single table.
        """
        ctx = _get_ctx()
        from services.types import ScanTarget

        target = ScanTarget(
            connector_id=connector_id,
            schema_name=schema,
            table_name=table,
        )
        result = await ctx.scan_service.scan(target)
        return {
            "connector_id":  result.connector_id,
            "databases":     result.databases_scanned,
            "schemas":       result.schemas_scanned,
            "tables":        result.tables_scanned,
            "fields":        result.fields_scanned,
            "diff": {
                "added_tables":    result.diff.get("added_tables", []),
                "removed_tables":  result.diff.get("removed_tables", []),
                "added_fields":    len(result.diff.get("added_fields", [])),
                "removed_fields":  len(result.diff.get("removed_fields", [])),
                "changed_fields":  len(result.diff.get("changed_fields", [])),
            },
        }

    # ── Tool: generate_definitions ────────────────────────────────────────────

    @mcp.tool()
    async def generate_definitions(
        connector_id: str,
        accept: bool = False,
    ) -> dict:
        """
        Generate LLM business definitions for all fields that don't have one yet.

        Uses RAG (semantic search over existing accepted definitions) as context
        before calling the LLM, so definitions improve as more are accepted.

        Args:
            connector_id: The connector/database identifier.
            accept: If True, automatically accept all generated definitions and
                    index them in Qdrant. If False (default), returns suggestions
                    only — use the /definitions/{field_id} PATCH endpoint to accept.

        Returns counts of definitions generated (and accepted if accept=True).
        """
        ctx = _get_ctx()
        dbs = await ctx.store.list_databases()
        db = next((d for d in dbs if d.connector_id == connector_id), None)
        if db is None:
            return {"error": f"Database '{connector_id}' not found"}

        definitions = await ctx.enrich_service.bootstrap(
            connector_id=connector_id,
            database_id=db.id,
            database_name=db.name,
        )

        accepted = 0
        if accept:
            for d in definitions:
                try:
                    await ctx.enrich_service.accept_definition(
                        definition=d,
                        connector_id=connector_id,
                        table_id="",
                        schema_id="",
                        database_name=db.name,
                        schema_name="",
                        semantic_type=None,
                    )
                    accepted += 1
                except Exception:
                    pass

        return {
            "connector_id":          connector_id,
            "definitions_generated": len(definitions),
            "definitions_accepted":  accepted,
            "definitions": [
                {
                    "field_id":            d.field_id,
                    "field_name":          d.field_name,
                    "business_definition": d.business_definition,
                    "confidence":          d.confidence,
                    "rag_context_count":   len(d.rag_context),
                }
                for d in definitions
            ],
        }

    # ── Tool: list_pending_reviews ────────────────────────────────────────────

    @mcp.tool()
    async def list_pending_reviews() -> list[dict]:
        """
        List all pending HitL classification review items.

        After a scan, fields classified as HIGHLY_SENSITIVE or PHI with low
        confidence are flagged for human review. This tool returns all unresolved
        items so an agent or human can decide to approve, reject, or override each.

        Use the REST API to resolve:
          PATCH /privacy/review/{id}  {"status": "approved" | "rejected" | "overridden"}

        Returns each pending item with its field_id, suggested classification,
        and creation timestamp.
        """
        ctx = _get_ctx()
        items = await ctx.store.get_pending_reviews(review_type="classification")
        return [
            {
                "id":              item.id,
                "field_id":        item.field_id,
                "review_type":     item.review_type,
                "suggested_value": item.suggested_value,
                "created_at":      item.created_at.isoformat(),
            }
            for item in items
        ]

    return mcp


# ── Entrypoint ─────────────────────────────────────────────────────────────────

def run_server() -> None:
    """Start the MCP server on the configured port (default 8011)."""
    _require_fastmcp()
    from config import get_settings
    from logger import setup_logging

    settings = get_settings()
    setup_logging(settings.log_level)

    mcp = create_mcp_server(host="0.0.0.0", port=settings.mcp_port)
    mcp.run(transport="sse")


if __name__ == "__main__":
    run_server()
