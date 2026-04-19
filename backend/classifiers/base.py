"""
FieldClassifier abstract base class.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from classifiers.types import Classification
from connectors.types import FieldMeta


class FieldClassifier(ABC):
    """
    Strategy interface for semantic type classification.

    Each implementation focuses on one signal:
      ConfigClassifier  — field name overrides from YAML
      PatternClassifier — regex rules on field name + samples
      SampleClassifier  — LLM reasoning over sampled values
      LLMClassifier     — LLM reasoning over field metadata only

    Returns a Classification. If the classifier cannot determine the
    semantic type, it returns Classification(confidence=0.0).
    """

    @abstractmethod
    async def classify(
        self,
        field: FieldMeta,
        table_name: str,
        schema_name: str,
        samples: list[Any] | None = None,
    ) -> Classification:
        """
        Classify a field and return a Classification result.

        Args:
            field:       FieldMeta from the connector (name, storage_type, tech_definition).
            table_name:  Table context — helps LLM-based classifiers.
            schema_name: Schema context.
            samples:     Sampled values from the field (may be None if sampling failed).

        Returns:
            Classification with semantic_type and confidence.
            Return confidence=0.0 to signal "no opinion".
        """
        ...
