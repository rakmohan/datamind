"""
EnrichService — business definition generation and management.

Definition priority (SEED_KNOWLEDGE.md):
  1. User-provided  — never overwritten
  2. LLM + RAG      — LLM generates using similar accepted definitions as context
  3. LLM + tech_def — LLM uses INFORMATION_SCHEMA description as context only
  4. LLM cold start — LLM from field name + type alone

Bootstrap flow:
  scan → tech_definitions seeded into FieldEntry → EnrichService.bootstrap()
  iterates fields without business_definition, generates in priority order,
  indexes accepted definitions in Qdrant for future RAG.
"""

from __future__ import annotations

from catalog.events import emit
from catalog.models import DefinitionSource
from catalog.store import CatalogStore
from classifiers.types import SemanticType
from connectors.types import FieldMeta
from llm.base import LLMProvider
from logger import get_logger
from services.types import Definition
from vectorstore.qdrant import DefinitionSearchResult, QdrantAdapter

logger = get_logger(__name__)


_GENERATE_SYSTEM = """\
You are a data catalog specialist at a data-driven company.
Your task is to write clear, concise business definitions for database fields.

A good business definition:
- Explains what the field represents in plain business language
- Notes important constraints, valid values, or how it is used
- Is 1–3 sentences, non-technical, readable by a non-engineer
- Does NOT restate the field name or storage type

Respond with JSON: {"business_definition": "...", "confidence": 0.0–1.0}
Set confidence lower when the field purpose is ambiguous.
"""


class EnrichService:
    """
    Args:
        store:   CatalogStore — reads/writes FieldEntry definitions.
        qdrant:  QdrantAdapter — semantic search and indexing.
        llm:     LLMProvider — definition generation.
    """

    def __init__(
        self,
        store: CatalogStore,
        qdrant: QdrantAdapter,
        llm: LLMProvider,
    ) -> None:
        self._store = store
        self._qdrant = qdrant
        self._llm = llm

    # ── Public API ────────────────────────────────────────────────────────────

    async def lookup_similar(
        self,
        field_name: str,
        semantic_type: str | None = None,
        top_k: int = 5,
    ) -> list[DefinitionSearchResult]:
        """Search Qdrant for fields with similar names and definitions."""
        return await self._qdrant.search_similar(
            field_name=field_name,
            semantic_type=semantic_type,
            top_k=top_k,
        )

    async def generate_definition(
        self,
        field: FieldMeta,
        table_name: str,
        schema_name: str,
        database_name: str,
        field_id: str,
        semantic_type: str | None = None,
        connector_id: str = "",
    ) -> Definition:
        """
        Generate a business definition for a field.

        Priority:
          - If similar definitions found in Qdrant → LLM + RAG
          - If tech_definition available → LLM + tech_definition
          - Otherwise → LLM cold start
        """
        # RAG lookup
        similar = await self.lookup_similar(
            field_name=field.name,
            semantic_type=semantic_type,
            top_k=5,
        )

        if similar:
            definition_source = DefinitionSource.LLM_RAG.value
        elif field.tech_definition:
            definition_source = DefinitionSource.LLM_TECH.value
        else:
            definition_source = DefinitionSource.LLM.value

        prompt = _build_prompt(
            field=field,
            table_name=table_name,
            schema_name=schema_name,
            database_name=database_name,
            semantic_type=semantic_type,
            similar=similar,
        )

        try:
            result = await self._llm.complete_json(prompt, system=_GENERATE_SYSTEM)
            business_definition = str(result.get("business_definition", "")).strip()
            confidence = float(result.get("confidence", 0.5))
        except Exception as exc:
            logger.warning(
                "enrich_service: LLM generation failed",
                field=field.name,
                error=str(exc),
            )
            business_definition = f"The {field.name.replace('_', ' ')} field."
            confidence = 0.1
            definition_source = DefinitionSource.LLM.value

        await emit.definition_generated(
            self._store,
            connector_id=connector_id,
            field_id=field_id,
            definition_source=definition_source,
        )

        return Definition(
            field_id=field_id,
            field_name=field.name,
            table_name=table_name,
            schema_name=schema_name,
            business_definition=business_definition,
            definition_source=definition_source,
            confidence=confidence,
            tech_definition=field.tech_definition,
            rag_context=[
                {
                    "field_name": r.field_name,
                    "table_name": r.table_name,
                    "business_definition": r.business_definition,
                    "score": r.score,
                }
                for r in similar
            ],
        )

    async def accept_definition(
        self,
        definition: Definition,
        connector_id: str,
        table_id: str,
        schema_id: str,
        database_name: str,
        schema_name: str,
        semantic_type: str | None = None,
    ) -> None:
        """
        Accept a definition:
          1. Persist to PostgreSQL (FieldEntry.business_definition)
          2. Index in Qdrant for future RAG
          3. Emit CatalogEvent
        """
        # Persist to catalog
        await self._store.update_field_definition(
            field_id=definition.field_id,
            business_definition=definition.business_definition,
            definition_source=definition.definition_source,
            qdrant_indexed=False,   # will update after Qdrant insert
        )

        # Index in Qdrant
        try:
            await self._qdrant.upsert_definition(
                field_id=definition.field_id,
                field_name=definition.field_name,
                table_name=definition.table_name,
                schema_name=schema_name,
                database_name=database_name,
                connector_id=connector_id,
                semantic_type=semantic_type,
                tech_definition=definition.tech_definition,
                business_definition=definition.business_definition,
                definition_source=definition.definition_source,
                table_id=table_id,
                schema_id=schema_id,
            )
            await self._store.update_field_definition(
                field_id=definition.field_id,
                business_definition=definition.business_definition,
                definition_source=definition.definition_source,
                qdrant_indexed=True,
            )
        except Exception as exc:
            logger.warning(
                "enrich_service: qdrant upsert failed",
                field_id=definition.field_id,
                error=str(exc),
            )

        await emit.definition_accepted(
            self._store,
            connector_id=connector_id,
            field_id=definition.field_id,
            definition_source=definition.definition_source,
        )

        logger.info(
            "definition accepted",
            field=definition.field_name,
            source=definition.definition_source,
            confidence=definition.confidence,
        )

    async def seed_tech_definitions(
        self,
        connector_id: str,
        database_id: str,
        database_name: str,
    ) -> int:
        """
        Seed Qdrant from fields that have a tech_definition but no business_definition.
        Uses tech_definition as the business_definition for seeded entries
        so they are available as RAG context for LLM generation.

        Returns number of fields seeded.
        """
        await self._qdrant.ensure_collection()
        fields = await self._store.get_fields_without_definition(database_id)

        seeded = 0
        for field_entry in fields:
            if not field_entry.tech_definition:
                continue

            try:
                await self._qdrant.upsert_definition(
                    field_id=field_entry.id,
                    field_name=field_entry.name,
                    table_name="",   # not resolved here; acceptable for seed
                    schema_name="",
                    database_name=database_name,
                    connector_id=connector_id,
                    semantic_type=field_entry.semantic_type,
                    tech_definition=field_entry.tech_definition,
                    business_definition=field_entry.tech_definition,  # seed value
                    definition_source=DefinitionSource.SEED.value,
                )
                seeded += 1
            except Exception as exc:
                logger.warning(
                    "seed_tech_definitions: qdrant upsert failed",
                    field_id=field_entry.id,
                    error=str(exc),
                )

        logger.info(
            "tech definitions seeded",
            connector_id=connector_id,
            seeded=seeded,
            candidates=len(fields),
        )
        return seeded

    async def bootstrap(
        self,
        connector_id: str,
        database_id: str,
        database_name: str,
        schema_name: str = "",
    ) -> list[Definition]:
        """
        Generate business definitions for all fields that currently have none.
        Useful after initial scan to populate the catalog.

        Does NOT auto-accept — returns Definition objects for human review.
        """
        await self._qdrant.ensure_collection()
        fields = await self._store.get_fields_without_definition(database_id)
        definitions: list[Definition] = []

        for field_entry in fields:
            field_meta = FieldMeta(
                name=field_entry.name,
                storage_type=field_entry.storage_type,
                is_nullable=field_entry.is_nullable,
                tech_definition=field_entry.tech_definition,
            )
            definition = await self.generate_definition(
                field=field_meta,
                table_name="",       # resolved by caller from table_id if needed
                schema_name=schema_name,
                database_name=database_name,
                field_id=field_entry.id,
                semantic_type=field_entry.semantic_type,
                connector_id=connector_id,
            )
            definitions.append(definition)

        logger.info(
            "bootstrap complete",
            connector_id=connector_id,
            definitions_generated=len(definitions),
        )
        return definitions


# ── Helpers ───────────────────────────────────────────────────────────────────

def _build_prompt(
    field: FieldMeta,
    table_name: str,
    schema_name: str,
    database_name: str,
    semantic_type: str | None,
    similar: list[DefinitionSearchResult],
) -> str:
    lines = [
        f"Field name:    {field.name}",
        f"Storage type:  {field.storage_type}",
        f"Table:         {table_name}",
        f"Schema:        {schema_name}",
        f"Database:      {database_name}",
    ]
    if semantic_type:
        lines.append(f"Semantic type: {semantic_type}")
    if field.tech_definition:
        lines.append(f"Technical description: {field.tech_definition}")

    if similar:
        lines.append("\nSimilar accepted definitions (for context):")
        for r in similar[:3]:
            lines.append(
                f'  • {r.field_name} ({r.table_name}): "{r.business_definition}"'
                f"  [similarity: {r.score:.2f}]"
            )

    return "\n".join(lines)
