"""
Field mappings loader.

Reads config/field_mappings.yaml and resolves obfuscated column names
to natural language descriptions. Used by ConfigClassifier (Phase 4)
as the highest-priority classification signal.

Usage:
    resolver = FieldMappingResolver.from_config()
    nl_name = resolver.resolve("cst_em_ad")  # → "customer email address"
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

from config import get_settings
from logger import get_logger

logger = get_logger(__name__)


class FieldMappingResolver:
    """
    Loads field_mappings.yaml and provides O(1) lookup.
    Keys are normalised to lower-case with spaces/hyphens replaced by underscores.
    """

    def __init__(self, mappings: dict[str, str]) -> None:
        self._mappings: dict[str, str] = {
            _normalise(k): v for k, v in mappings.items()
        }

    # ── Factory ───────────────────────────────────────────────────────────────

    @classmethod
    def from_file(cls, path: str | Path) -> FieldMappingResolver:
        path = Path(path)
        if not path.exists():
            logger.warning("field_mappings file not found — using empty resolver", path=str(path))
            return cls({})
        with path.open() as f:
            raw = yaml.safe_load(f) or {}
        logger.info("field_mappings loaded", path=str(path), entry_count=len(raw))
        return cls(raw)

    @classmethod
    def from_config(cls) -> FieldMappingResolver:
        settings = get_settings()
        # Path may be relative to the backend directory or absolute
        p = Path(settings.field_mappings_path)
        if not p.is_absolute():
            # config/ lives at project root (datamind/), two levels above this file
            # (connectors/ → backend/ → datamind/)
            project_root = Path(__file__).resolve().parents[2]
            p = project_root / settings.field_mappings_path
        return cls.from_file(p)

    # ── Lookup ────────────────────────────────────────────────────────────────

    def resolve(self, column_name: str) -> str | None:
        """
        Return the natural language name for a column, or None if no mapping exists.
        Matching is case-insensitive; underscores, spaces, and hyphens are treated equally.
        """
        return self._mappings.get(_normalise(column_name))

    def __contains__(self, column_name: str) -> bool:
        return _normalise(column_name) in self._mappings

    def __len__(self) -> int:
        return len(self._mappings)


def _normalise(name: str) -> str:
    return name.lower().replace(" ", "_").replace("-", "_")


@lru_cache(maxsize=1)
def get_field_mapping_resolver() -> FieldMappingResolver:
    """Module-level cached resolver — loaded once per process."""
    return FieldMappingResolver.from_config()
