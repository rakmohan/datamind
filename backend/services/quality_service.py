"""
QualityService — table-level quality scoring.

Three dimensions (configurable weights via .env):
  completeness  (default 40%) — 1 - avg(null_ratio per field)
  uniqueness    (default 30%) — avg(distinct_ratio per field)
  freshness     (default 30%) — recency of last_modified timestamp

Final score = completeness * w1 + uniqueness * w2 + freshness * w3
All scores are in [0.0, 1.0].
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta

from catalog.events import emit
from catalog.store import CatalogStore
from config import get_settings
from connectors.registry import ConnectorRegistry
from connectors.types import TableStats
from logger import get_logger
from services.types import QualityDimensions, QualityScore

logger = get_logger(__name__)


# Freshness decay table: (max_age_days, score)
_FRESHNESS_SCALE: list[tuple[int, float]] = [
    (1,   1.00),
    (7,   0.90),
    (30,  0.75),
    (90,  0.55),
    (365, 0.30),
]
_FRESHNESS_FLOOR = 0.10


class QualityService:
    """
    Args:
        registry:  ConnectorRegistry — source of table statistics.
        store:     CatalogStore — persists quality scores.
    """

    def __init__(self, registry: ConnectorRegistry, store: CatalogStore) -> None:
        self._registry = registry
        self._store = store
        self._settings = get_settings()

    # ── Public API ────────────────────────────────────────────────────────────

    async def score_table(
        self,
        connector_id: str,
        schema: str,
        table: str,
        table_id: str,
    ) -> QualityScore:
        """
        Compute quality score for a table and persist it to the catalog.
        Returns a QualityScore.
        """
        connector = self._registry.get(connector_id)
        stats = await connector.get_table_stats(schema=schema, table=table)

        dimensions = _compute_dimensions(stats, self._settings)
        overall = (
            dimensions.completeness * self._settings.quality_completeness_weight
            + dimensions.uniqueness  * self._settings.quality_uniqueness_weight
            + dimensions.freshness   * self._settings.quality_freshness_weight
        )

        score = QualityScore(
            connector_id=connector_id,
            database=stats.database,
            schema=schema,
            table=table,
            table_id=table_id,
            row_count=stats.row_count,
            dimensions=dimensions,
            overall=round(overall, 4),
            scored_at=datetime.now(timezone.utc),
            below_threshold=overall < self._settings.quality_alert_threshold,
        )

        await self._store.update_table_quality(
            table_id=table_id,
            quality_score=score.overall,
            row_count=stats.row_count,
            last_scanned_at=score.scored_at,
        )

        await emit.quality_scored(
            self._store,
            connector_id=connector_id,
            table_id=table_id,
            quality_score=score.overall,
        )

        logger.info(
            "quality_service: scored",
            connector=connector_id,
            schema=schema,
            table=table,
            overall=score.overall,
            completeness=dimensions.completeness,
            uniqueness=dimensions.uniqueness,
            freshness=dimensions.freshness,
            below_threshold=score.below_threshold,
        )

        return score


# ── Computation ───────────────────────────────────────────────────────────────

def _compute_dimensions(stats: TableStats, settings: any) -> QualityDimensions:
    completeness = _completeness(stats)
    uniqueness   = _uniqueness(stats)
    freshness    = _freshness(stats.last_modified)
    return QualityDimensions(
        completeness=round(completeness, 4),
        uniqueness=round(uniqueness, 4),
        freshness=round(freshness, 4),
    )


def _completeness(stats: TableStats) -> float:
    """1 - average null ratio across all fields that have null count data."""
    if not stats.row_count or stats.row_count == 0:
        return 1.0   # empty table — no nulls

    if not stats.null_counts:
        return 1.0   # no null data available — assume complete

    ratios = [
        min(1.0, null_count / stats.row_count)
        for null_count in stats.null_counts.values()
        if null_count is not None
    ]
    if not ratios:
        return 1.0

    return 1.0 - (sum(ratios) / len(ratios))


def _uniqueness(stats: TableStats) -> float:
    """Average distinct-value ratio across fields."""
    if not stats.row_count or stats.row_count == 0:
        return 1.0

    if not stats.distinct_counts:
        return 0.5   # unknown — use neutral

    ratios = [
        min(1.0, distinct / stats.row_count)
        for distinct in stats.distinct_counts.values()
        if distinct is not None
    ]
    if not ratios:
        return 0.5

    return sum(ratios) / len(ratios)


def _freshness(last_modified: datetime | None) -> float:
    """Score based on days since last_modified."""
    if last_modified is None:
        return 0.5   # unknown — neutral

    now = datetime.now(timezone.utc)
    # Ensure timezone-aware comparison
    if last_modified.tzinfo is None:
        last_modified = last_modified.replace(tzinfo=timezone.utc)

    age_days = (now - last_modified).total_seconds() / 86400

    for max_days, score in _FRESHNESS_SCALE:
        if age_days <= max_days:
            return score

    return _FRESHNESS_FLOOR
