"""
ClassifyService — semantic type classification and privacy tagging.

For each field:
  1. Optionally sample values via the connector (up to SAMPLE_SIZE rows)
  2. Run CompositeClassifier (Config → Pattern → Sample → LLM)
  3. Update FieldEntry in catalog with semantic_type, privacy_class, IP class, PII/PCI/PHI
  4. If HIGHLY_SENSITIVE or PHI and confidence < threshold → create ReviewItem (HitL)
  5. Emit CatalogEvent
"""

from __future__ import annotations

from typing import Any

from catalog.events import emit
from catalog.store import CatalogStore
from classifiers.composite import CompositeClassifier
from classifiers.types import Classification
from config import get_settings
from connectors.registry import ConnectorRegistry
from connectors.types import FieldMeta, TableSchema
from logger import get_logger
from services.types import ScanTarget

logger = get_logger(__name__)


class ClassifyService:
    """
    Args:
        registry:    ConnectorRegistry — used to sample field values.
        store:       CatalogStore — persists classification results.
        classifier:  CompositeClassifier instance.
    """

    def __init__(
        self,
        registry: ConnectorRegistry,
        store: CatalogStore,
        classifier: CompositeClassifier,
    ) -> None:
        self._registry = registry
        self._store = store
        self._classifier = classifier
        self._settings = get_settings()

    # ── Public API ────────────────────────────────────────────────────────────

    async def classify_field(
        self,
        field: FieldMeta,
        table_name: str,
        schema_name: str,
        samples: list[Any] | None = None,
    ) -> Classification:
        """Classify a single field. Pure computation — does not write to catalog."""
        return await self._classifier.classify(
            field=field,
            table_name=table_name,
            schema_name=schema_name,
            samples=samples,
        )

    async def classify_table(
        self,
        connector_id: str,
        table_schema: TableSchema,
        table_id: str,
    ) -> list[tuple[FieldMeta, Classification]]:
        """
        Classify all fields in a table, persist results, create review items.

        Returns list of (FieldMeta, Classification) pairs.
        """
        connector = self._registry.get(connector_id)
        results: list[tuple[FieldMeta, Classification]] = []

        for field_meta in table_schema.fields:
            # Sample field values
            samples: list[Any] = []
            try:
                samples = await connector.sample_field(
                    schema=table_schema.schema,
                    table=table_schema.name,
                    field=field_meta.name,
                    n=self._settings.sample_size,
                )
            except Exception as exc:
                logger.warning(
                    "classify_service: sample_field failed — proceeding without samples",
                    schema=table_schema.schema,
                    table=table_schema.name,
                    field=field_meta.name,
                    error=str(exc),
                )

            classification = await self.classify_field(
                field=field_meta,
                table_name=table_schema.name,
                schema_name=table_schema.schema,
                samples=samples or None,
            )

            # Persist classification to catalog
            field_entries = await self._store.list_fields(table_id)
            field_entry = next(
                (f for f in field_entries if f.name == field_meta.name), None
            )

            if field_entry:
                await self._store.update_field_classification(
                    field_id=field_entry.id,
                    semantic_type=classification.semantic_type.value,
                    privacy_class=classification.privacy_class,
                    ip_class=classification.ip_class,
                    pii=classification.pii,
                    pci=classification.pci,
                    phi=classification.phi,
                    confidence=classification.confidence,
                )

                await emit.field_classified(
                    self._store,
                    connector_id=connector_id,
                    field_id=field_entry.id,
                    semantic_type=classification.semantic_type.value,
                    privacy_class=classification.privacy_class,
                    confidence=classification.confidence,
                )

                # HitL: create review item for highly sensitive / PHI fields
                # when confidence is below threshold
                if classification.needs_review(self._settings.classification_confidence_threshold):
                    await self._store.create_review_item(
                        field_id=field_entry.id,
                        review_type="classification",
                        suggested_value={
                            "semantic_type": classification.semantic_type.value,
                            "privacy_class": classification.privacy_class,
                            "ip_class": classification.ip_class,
                            "pii": classification.pii,
                            "pci": classification.pci,
                            "phi": classification.phi,
                            "confidence": classification.confidence,
                        },
                    )
                    await emit.review_requested(
                        self._store,
                        field_id=field_entry.id,
                        review_type="classification",
                        reason=(
                            f"Classified as {classification.privacy_class} / PHI={classification.phi} "
                            f"with confidence {classification.confidence:.2f} < {self._settings.classification_confidence_threshold}"
                        ),
                    )
                    logger.info(
                        "classify_service: review requested",
                        field=field_meta.name,
                        privacy_class=classification.privacy_class,
                        confidence=classification.confidence,
                    )

            results.append((field_meta, classification))

        logger.info(
            "classify_table complete",
            connector=connector_id,
            schema=table_schema.schema,
            table=table_schema.name,
            fields=len(results),
        )
        return results
