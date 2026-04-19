"""
ScanService — schema introspection and snapshot management.

Responsibilities:
  - Traverse connector hierarchy (schemas → tables → fields)
  - Upsert DatabaseEntry / SchemaEntry / TableEntry / FieldEntry in catalog
  - Save immutable SchemaSnapshot after each scan
  - Compute SchemaDiff against the previous snapshot
  - Emit CatalogEvents for audit log
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from catalog.events import emit
from catalog.models import SchemaDiff, SchemaSnapshot
from catalog.store import CatalogStore
from connectors.registry import ConnectorRegistry
from connectors.types import TableSchema
from logger import get_logger
from services.types import ScanResult, ScanTarget

logger = get_logger(__name__)


class ScanService:
    """
    Args:
        registry:  ConnectorRegistry — source of DatabaseConnector instances.
        store:     CatalogStore — persistence layer.
    """

    def __init__(self, registry: ConnectorRegistry, store: CatalogStore) -> None:
        self._registry = registry
        self._store = store

    # ── Public API ────────────────────────────────────────────────────────────

    async def scan(self, target: ScanTarget) -> ScanResult:
        """
        Scan the target scope and persist all discovered schema metadata.
        Returns a ScanResult with counts and diff information.
        """
        connector = self._registry.get(target.connector_id)
        started_at = datetime.now(timezone.utc)

        # Determine database name
        db_name = target.database or target.connector_id
        db_type = type(connector).__name__.lower().replace("connector", "")

        await emit.scan_started(
            self._store, connector_id=target.connector_id, database_name=db_name
        )

        # Upsert database entry
        db_entry = await self._store.upsert_database(
            connector_id=target.connector_id, name=db_name, db_type=db_type
        )

        # Determine schemas to scan
        if target.schema:
            schemas = [target.schema]
        else:
            schemas = await connector.list_schemas()

        schemas_scanned = 0
        tables_scanned = 0
        fields_scanned = 0
        snapshot_data: dict[str, Any] = {"tables": {}}

        for schema_name in schemas:
            schema_entry = await self._store.upsert_schema(db_entry.id, schema_name)

            tables = (
                [await connector.describe_table(schema_name, target.table)]
                if target.table
                else await _list_and_describe(connector, schema_name)
            )

            schemas_scanned += 1

            for table_schema in tables:
                table_entry = await self._store.upsert_table(
                    schema_id=schema_entry.id,
                    name=table_schema.name,
                    description=table_schema.description,
                )

                for field_meta in table_schema.fields:
                    await self._store.upsert_field(
                        table_id=table_entry.id,
                        name=field_meta.name,
                        storage_type=field_meta.storage_type,
                        ordinal_position=field_meta.ordinal_position,
                        is_nullable=field_meta.is_nullable,
                        is_primary_key=field_meta.is_primary_key,
                        is_foreign_key=field_meta.is_foreign_key,
                        tech_definition=field_meta.tech_definition,
                    )
                    fields_scanned += 1

                tables_scanned += 1

                # Accumulate snapshot data
                key = f"{schema_name}.{table_schema.name}"
                snapshot_data["tables"][key] = _serialise_table(table_schema)

        # Save snapshot
        snapshot = await self._store.save_snapshot(
            connector_id=target.connector_id,
            database_name=db_name,
            schema_name=target.schema,
            snapshot_data=snapshot_data,
        )

        # Compute diff vs previous snapshot
        has_diff = False
        diff_summary: dict = {}
        prev_snapshot = await self._store.get_latest_snapshot(
            connector_id=target.connector_id,
            database_name=db_name,
            schema_name=target.schema,
        )
        # get_latest_snapshot returns the most recent — but we just inserted one,
        # so we need the one *before* the current snapshot.
        prev_snapshot = await self._store.get_previous_snapshot(
            connector_id=target.connector_id,
            database_name=db_name,
            schema_name=target.schema,
            before_id=snapshot.id,
        )

        if prev_snapshot:
            diff = _compute_diff(prev_snapshot.snapshot_data, snapshot_data)
            has_diff = bool(
                diff["added_tables"]
                or diff["removed_tables"]
                or diff["added_fields"]
                or diff["removed_fields"]
                or diff["changed_fields"]
            )
            if has_diff:
                await self._store.save_diff(
                    connector_id=target.connector_id,
                    previous_snapshot_id=prev_snapshot.id,
                    current_snapshot_id=snapshot.id,
                    **diff,
                )
                diff_summary = {
                    "added_tables":   len(diff["added_tables"]),
                    "removed_tables": len(diff["removed_tables"]),
                    "added_fields":   sum(len(v) for v in diff["added_fields"].values()),
                    "removed_fields": sum(len(v) for v in diff["removed_fields"].values()),
                    "changed_fields": sum(len(v) for v in diff["changed_fields"].values()),
                }
                await emit.schema_diff_detected(
                    self._store, connector_id=target.connector_id, diff_summary=diff_summary
                )

        completed_at = datetime.now(timezone.utc)
        await emit.scan_completed(
            self._store,
            connector_id=target.connector_id,
            database_id=db_entry.id,
            table_count=tables_scanned,
            field_count=fields_scanned,
        )

        logger.info(
            "scan complete",
            connector_id=target.connector_id,
            schemas=schemas_scanned,
            tables=tables_scanned,
            fields=fields_scanned,
            has_diff=has_diff,
        )

        return ScanResult(
            connector_id=target.connector_id,
            database_name=db_name,
            database_id=db_entry.id,
            schemas_scanned=schemas_scanned,
            tables_scanned=tables_scanned,
            fields_scanned=fields_scanned,
            new_snapshot_id=snapshot.id,
            has_diff=has_diff,
            diff_summary=diff_summary,
            started_at=started_at,
            completed_at=completed_at,
        )


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _list_and_describe(connector: Any, schema_name: str) -> list[TableSchema]:
    """List tables and describe each one."""
    table_metas = await connector.list_tables(schema_name)
    tables: list[TableSchema] = []
    for tm in table_metas:
        try:
            schema = await connector.describe_table(schema_name, tm.name)
            tables.append(schema)
        except Exception as exc:
            logger.warning(
                "describe_table failed — skipping",
                schema=schema_name,
                table=tm.name,
                error=str(exc),
            )
    return tables


def _serialise_table(table_schema: TableSchema) -> dict:
    """Serialise a TableSchema to a snapshot-compatible dict."""
    return {
        "description": table_schema.description,
        "fields": {
            f.name: {
                "storage_type": f.storage_type,
                "is_nullable": f.is_nullable,
                "ordinal_position": f.ordinal_position,
                "tech_definition": f.tech_definition,
            }
            for f in table_schema.fields
        },
    }


def _compute_diff(previous: dict, current: dict) -> dict:
    """
    Diff two snapshot dicts.

    Returns dict with keys:
      added_tables, removed_tables  — list[str]
      added_fields, removed_fields  — dict[table_key → list[field_name]]
      changed_fields                — dict[table_key → list[{field, old, new}]]
    """
    prev_tables: set[str] = set(previous.get("tables", {}).keys())
    curr_tables: set[str] = set(current.get("tables", {}).keys())

    added_tables = sorted(curr_tables - prev_tables)
    removed_tables = sorted(prev_tables - curr_tables)
    added_fields: dict[str, list[str]] = {}
    removed_fields: dict[str, list[str]] = {}
    changed_fields: dict[str, list[dict]] = {}

    for table_key in prev_tables & curr_tables:
        prev_fields: dict = previous["tables"][table_key].get("fields", {})
        curr_fields: dict = current["tables"][table_key].get("fields", {})

        added = sorted(set(curr_fields) - set(prev_fields))
        removed = sorted(set(prev_fields) - set(curr_fields))
        changed = []

        for field_name in set(prev_fields) & set(curr_fields):
            pf = prev_fields[field_name]
            cf = curr_fields[field_name]
            changes = {
                k: {"old": pf.get(k), "new": cf.get(k)}
                for k in ("storage_type", "is_nullable")
                if pf.get(k) != cf.get(k)
            }
            if changes:
                changed.append({"field": field_name, "changes": changes})

        if added:
            added_fields[table_key] = added
        if removed:
            removed_fields[table_key] = removed
        if changed:
            changed_fields[table_key] = changed

    return {
        "added_tables":   added_tables,
        "removed_tables": removed_tables,
        "added_fields":   added_fields,
        "removed_fields": removed_fields,
        "changed_fields": changed_fields,
    }
