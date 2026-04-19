"""
CompositeClassifier — chains all four classifiers in priority order.

Priority:
  1. ConfigClassifier     (field_mappings.yaml)    confidence=1.0 on match
  2. PatternClassifier    (regex)                  confidence≈0.75–0.95
  3. SampleClassifier     (LLM + sampled values)   confidence from LLM
  4. LLMClassifier        (LLM + metadata only)    confidence from LLM, capped at 0.85

Merge strategy:
  - Run all classifiers (except those skipped due to missing data).
  - Accept the first result whose confidence ≥ the configured threshold.
  - If no result meets threshold, fall back to the highest-confidence result.
  - If all results are GENERIC or zero-confidence, return GENERIC.

The threshold is read from config (classification_confidence_threshold, default 0.8).
Fields that end up below threshold are flagged for HitL review.
"""

from __future__ import annotations

from typing import Any

from classifiers.base import FieldClassifier
from classifiers.config import ConfigClassifier
from classifiers.llm_classifier import LLMClassifier
from classifiers.pattern import PatternClassifier
from classifiers.sample import SampleClassifier
from classifiers.types import Classification, SemanticType
from connectors.types import FieldMeta
from logger import get_logger

logger = get_logger(__name__)


class CompositeClassifier(FieldClassifier):
    """
    Orchestrates the four-stage classification pipeline.

    Args:
        config_cls:   ConfigClassifier instance.
        pattern_cls:  PatternClassifier instance.
        sample_cls:   SampleClassifier instance (needs LLM).
        llm_cls:      LLMClassifier instance (needs LLM).
        threshold:    Confidence threshold — accept immediately if met.
    """

    def __init__(
        self,
        config_cls: ConfigClassifier,
        pattern_cls: PatternClassifier,
        sample_cls: SampleClassifier,
        llm_cls: LLMClassifier,
        threshold: float = 0.8,
    ) -> None:
        self._stages: list[tuple[str, FieldClassifier]] = [
            ("config",   config_cls),
            ("pattern",  pattern_cls),
            ("sample",   sample_cls),
            ("llm",      llm_cls),
        ]
        self._threshold = threshold

    async def classify(
        self,
        field: FieldMeta,
        table_name: str,
        schema_name: str,
        samples: list[Any] | None = None,
    ) -> Classification:
        best: Classification = Classification(confidence=0.0)
        best_stage = "none"

        for stage_name, classifier in self._stages:
            result = await classifier.classify(
                field=field,
                table_name=table_name,
                schema_name=schema_name,
                samples=samples,
            )

            if result.confidence > best.confidence:
                best = result
                best_stage = stage_name

            # Early exit: first stage to meet threshold wins
            if result.confidence >= self._threshold and result.semantic_type != SemanticType.GENERIC:
                logger.info(
                    "composite_classifier: accepted",
                    field=field.name,
                    stage=stage_name,
                    semantic_type=result.semantic_type.value,
                    confidence=result.confidence,
                )
                return result

        # No stage met threshold — return best available result
        logger.info(
            "composite_classifier: below threshold",
            field=field.name,
            best_stage=best_stage,
            semantic_type=best.semantic_type.value,
            confidence=best.confidence,
            threshold=self._threshold,
        )
        return best

    @classmethod
    def from_config(cls) -> CompositeClassifier:
        """Build CompositeClassifier from application config (uses LLM provider factory)."""
        from config import get_settings
        from llm import get_llm_provider

        settings = get_settings()
        llm = get_llm_provider()

        return cls(
            config_cls=ConfigClassifier(),
            pattern_cls=PatternClassifier(),
            sample_cls=SampleClassifier(llm=llm),
            llm_cls=LLMClassifier(llm=llm),
            threshold=settings.classification_confidence_threshold,
        )
