"""
Shared types for the service layer.

These types flow between services, agent nodes, API routes, and MCP tools.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class ScanTarget:
    """
    Scope of a scan operation.

    Set schema/table to None to scan all at that level.

    Examples:
        ScanTarget(connector_id="bq_prod")                      # full database
        ScanTarget(connector_id="bq_prod", schema="analytics")  # one schema
        ScanTarget(connector_id="bq_prod", schema="analytics", table="orders")  # one table
    """
    connector_id: str
    database: str | None = None     # override database name (defaults to connector's default)
    schema: str | None = None       # None = all schemas
    table: str | None = None        # None = all tables in schema


@dataclass
class ScanResult:
    """Result of a ScanService.scan() call."""
    connector_id: str
    database_name: str
    database_id: str
    schemas_scanned: int
    tables_scanned: int
    fields_scanned: int
    new_snapshot_id: str
    has_diff: bool = False
    diff_summary: dict = field(default_factory=dict)
    started_at: datetime | None = None
    completed_at: datetime | None = None


@dataclass
class QualityDimensions:
    """Individual quality dimension scores (all in [0, 1])."""
    completeness: float   # 1 - avg null ratio across fields
    uniqueness: float     # avg distinct-value ratio across fields
    freshness: float      # recency of last_modified timestamp


@dataclass
class QualityScore:
    """Full quality scoring result for a table."""
    connector_id: str
    database: str
    schema: str
    table: str
    table_id: str
    row_count: int | None
    dimensions: QualityDimensions
    overall: float             # weighted composite
    scored_at: datetime | None = None
    below_threshold: bool = False   # True when overall < settings.quality_alert_threshold


@dataclass
class Definition:
    """
    A generated or user-provided business definition for a field.
    Not yet persisted — call EnrichService.accept_definition() to save.
    """
    field_id: str
    field_name: str
    table_name: str
    schema_name: str
    business_definition: str
    definition_source: str        # llm | llm_rag | llm_tech | seed | user
    confidence: float = 0.0
    tech_definition: str | None = None
    rag_context: list[dict] = field(default_factory=list)  # similar field defs used as context
