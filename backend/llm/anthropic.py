"""
AnthropicProvider — LLMProvider backed by the Anthropic Messages API.
"""

from __future__ import annotations

import json

from llm.base import LLMProvider
from logger import get_logger

logger = get_logger(__name__)

try:
    import anthropic as _anthropic_sdk
    _HAS_ANTHROPIC = True
except ImportError:
    _HAS_ANTHROPIC = False


class AnthropicProvider(LLMProvider):
    """
    Async Anthropic LLM provider.

    Args:
        api_key:    Anthropic API key.
        model:      Model ID, e.g. "claude-sonnet-4-6".
    """

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-6") -> None:
        if not _HAS_ANTHROPIC:
            raise ImportError(
                "anthropic SDK is required. Install with: pip install anthropic"
            )
        self._model = model
        self._client = _anthropic_sdk.AsyncAnthropic(api_key=api_key)

    async def complete(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> str:
        kwargs: dict = dict(
            model=self._model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        if system:
            kwargs["system"] = system
        # temperature is not yet supported on all Anthropic models via this param
        response = await self._client.messages.create(**kwargs)
        return response.content[0].text

    async def complete_json(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 512,
    ) -> dict:
        json_system = (system + "\n" if system else "") + (
            "You must respond with valid JSON only. No prose, no markdown fences."
        )
        text = await self.complete(prompt, system=json_system, max_tokens=max_tokens)
        text = text.strip()
        # Strip optional markdown fences
        if text.startswith("```"):
            lines = text.splitlines()
            text = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            logger.warning("anthropic complete_json parse error", error=str(exc), raw=text[:200])
            raise ValueError(f"LLM did not return valid JSON: {text[:200]}") from exc
