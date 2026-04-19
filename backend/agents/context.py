"""
AgentContext — dependency container for all DataMind agent graphs.

Passed to graph factory functions so nodes can call services without
global state. Created once at application startup and reused.
"""

from __future__ import annotations

from dataclasses import dataclass

from catalog.store import CatalogStore
from classifiers.composite import CompositeClassifier
from connectors.registry import ConnectorRegistry
from llm.base import LLMProvider
from services.classify_service import ClassifyService
from services.enrich_service import EnrichService
from services.quality_service import QualityService
from services.scan_service import ScanService
from vectorstore.qdrant import QdrantAdapter


@dataclass
class AgentContext:
    """
    All service dependencies for the agent layer.

    Create via AgentContext.build() to initialise from application config.
    """
    registry:          ConnectorRegistry
    store:             CatalogStore
    scan_service:      ScanService
    classify_service:  ClassifyService
    quality_service:   QualityService
    enrich_service:    EnrichService
    qdrant:            QdrantAdapter
    llm:               LLMProvider

    @classmethod
    def build(cls) -> AgentContext:
        """
        Assemble AgentContext from application config.
        Called once at FastAPI startup (lifespan).
        """
        from catalog.postgres_store import PostgresCatalogStore
        from classifiers.composite import CompositeClassifier
        from config import get_settings
        from llm import get_llm_provider

        settings = get_settings()

        registry = ConnectorRegistry.get_instance()
        store    = PostgresCatalogStore(settings.catalog_postgres_dsn)
        qdrant   = QdrantAdapter.from_config()
        llm      = get_llm_provider()

        classifier = CompositeClassifier.from_config()

        # ── Auto-register connectors from config ──────────────────────────────
        _register_connectors_from_config(registry, settings)

        return cls(
            registry=registry,
            store=store,
            scan_service=ScanService(registry=registry, store=store),
            classify_service=ClassifyService(
                registry=registry, store=store, classifier=classifier
            ),
            quality_service=QualityService(registry=registry, store=store),
            enrich_service=EnrichService(store=store, qdrant=qdrant, llm=llm),
            qdrant=qdrant,
            llm=llm,
        )

    async def close(self) -> None:
        """Release all resources — call on application shutdown."""
        await self.store.close()       # type: ignore[attr-defined]
        await self.qdrant.close()
        await self.registry.close_all()


def _register_connectors_from_config(registry: ConnectorRegistry, settings) -> None:
    """
    Register connectors from environment config at startup.

    - PG_CONNECTOR_DSN + PG_CONNECTOR_ID  → PostgresConnector
    - BQ_PROJECT_ID + BQ_CREDENTIALS_FILE → BigQueryConnector
    """
    from logger import get_logger
    logger = get_logger(__name__)

    # ── PostgreSQL connector ──────────────────────────────────────────────────
    if settings.pg_connector_dsn:
        try:
            from connectors.postgres import PostgresConnector
            conn = PostgresConnector(
                connector_id=settings.pg_connector_id,
                dsn=settings.pg_connector_dsn,
            )
            registry.register(settings.pg_connector_id, conn)
        except Exception as exc:
            logger.warning(
                "failed to register postgres connector",
                connector_id=settings.pg_connector_id,
                error=str(exc),
            )

    # ── BigQuery connector ────────────────────────────────────────────────────
    if settings.bq_project_id:
        try:
            from connectors.bigquery import BigQueryConnector
            conn = BigQueryConnector(
                connector_id=settings.bq_project_id,
                project_id=settings.bq_project_id,
                credentials_file=settings.bq_credentials_file or None,
                location=settings.bq_location,
            )
            registry.register(settings.bq_project_id, conn)
        except Exception as exc:
            logger.warning(
                "failed to register bigquery connector",
                connector_id=settings.bq_project_id,
                error=str(exc),
            )
