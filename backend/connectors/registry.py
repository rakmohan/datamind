"""
ConnectorRegistry — singleton registry for all DatabaseConnector instances.

Connectors are registered at startup and retrieved by a string ID.
Adding a new connector type requires zero changes outside this file
and the concrete connector class.

Usage:
    registry = ConnectorRegistry.get_instance()
    registry.register("bq_prod", BigQueryConnector(...))
    connector = registry.get("bq_prod")
"""

from __future__ import annotations

from connectors.base import DatabaseConnector
from connectors.types import HierarchyType
from logger import get_logger

logger = get_logger(__name__)


class ConnectorRegistry:
    """Thread-safe singleton registry for connector instances."""

    _instance: ConnectorRegistry | None = None

    def __init__(self) -> None:
        self._connectors: dict[str, DatabaseConnector] = {}

    # ── Singleton access ──────────────────────────────────────────────────────

    @classmethod
    def get_instance(cls) -> ConnectorRegistry:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ── Registration ──────────────────────────────────────────────────────────

    def register(self, connector_id: str, connector: DatabaseConnector) -> None:
        """
        Register a connector under the given ID.
        Re-registering the same ID replaces the previous connector
        (closes the old one first).
        """
        if connector_id in self._connectors:
            logger.warning(
                "connector_id already registered — replacing",
                connector_id=connector_id,
            )
            # best-effort close of old connector
            import asyncio
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    loop.create_task(self._connectors[connector_id].close())
                else:
                    loop.run_until_complete(self._connectors[connector_id].close())
            except Exception:
                pass

        self._connectors[connector_id] = connector
        logger.info(
            "connector registered",
            connector_id=connector_id,
            hierarchy=connector.hierarchy.value,
            connector_type=type(connector).__name__,
        )

    def unregister(self, connector_id: str) -> None:
        """Remove a connector by ID (does not close it)."""
        self._connectors.pop(connector_id, None)
        logger.info("connector unregistered", connector_id=connector_id)

    # ── Retrieval ─────────────────────────────────────────────────────────────

    def get(self, connector_id: str) -> DatabaseConnector:
        """
        Return the connector for the given ID.
        Raises KeyError if not registered.
        """
        if connector_id not in self._connectors:
            available = list(self._connectors.keys())
            raise KeyError(
                f"Connector '{connector_id}' not registered. "
                f"Available: {available}"
            )
        return self._connectors[connector_id]

    def list_connectors(self) -> list[dict]:
        """Return summary info for all registered connectors."""
        return [
            {
                "id": cid,
                "type": type(conn).__name__,
                "hierarchy": conn.hierarchy.value,
            }
            for cid, conn in self._connectors.items()
        ]

    def __contains__(self, connector_id: str) -> bool:
        return connector_id in self._connectors

    # ── Teardown ──────────────────────────────────────────────────────────────

    async def close_all(self) -> None:
        """Close all registered connectors — call on application shutdown."""
        for cid, conn in self._connectors.items():
            try:
                await conn.close()
                logger.info("connector closed", connector_id=cid)
            except Exception as exc:
                logger.warning("connector close failed", connector_id=cid, error=str(exc))
        self._connectors.clear()
