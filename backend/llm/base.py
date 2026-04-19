"""
LLMProvider abstract base class.

Thin abstraction so classifiers, enrichment nodes, and other components
are not coupled to a specific LLM vendor.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class LLMProvider(ABC):
    """Minimal async LLM interface used across the DataMind agent."""

    @abstractmethod
    async def complete(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> str:
        """Return the raw text completion for a prompt."""
        ...

    @abstractmethod
    async def complete_json(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 512,
    ) -> dict:
        """
        Return a parsed JSON dict from the LLM response.
        Implementations must instruct the model to output valid JSON.
        Raises ValueError if the response cannot be parsed.
        """
        ...
