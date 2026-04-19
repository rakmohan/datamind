"""
OpenAIProvider — LLMProvider backed by the OpenAI Chat Completions API.
"""

from __future__ import annotations

import json

from llm.base import LLMProvider
from logger import get_logger

logger = get_logger(__name__)

try:
    from openai import AsyncOpenAI as _AsyncOpenAI
    _HAS_OPENAI = True
except ImportError:
    _HAS_OPENAI = False


class OpenAIProvider(LLMProvider):
    """
    Async OpenAI LLM provider.

    Args:
        api_key:    OpenAI API key.
        model:      Model ID, e.g. "gpt-4o".
    """

    def __init__(self, api_key: str, model: str = "gpt-4o") -> None:
        if not _HAS_OPENAI:
            raise ImportError(
                "openai SDK is required. Install with: pip install openai"
            )
        self._model = model
        self._client = _AsyncOpenAI(api_key=api_key)

    async def complete(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        response = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return response.choices[0].message.content or ""

    async def complete_json(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 512,
    ) -> dict:
        json_system = (system + "\n" if system else "") + (
            "You must respond with valid JSON only. No prose, no markdown fences."
        )
        messages = [
            {"role": "system", "content": json_system},
            {"role": "user", "content": prompt},
        ]
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        text = response.choices[0].message.content or "{}"
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            logger.warning("openai complete_json parse error", error=str(exc), raw=text[:200])
            raise ValueError(f"LLM did not return valid JSON: {text[:200]}") from exc
