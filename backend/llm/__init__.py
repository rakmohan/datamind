from llm.base import LLMProvider
from llm.anthropic import AnthropicProvider
from llm.openai import OpenAIProvider

__all__ = ["LLMProvider", "AnthropicProvider", "OpenAIProvider"]


def get_llm_provider(provider: str = "", model: str = "", api_key: str = "") -> LLMProvider:
    """
    Factory — returns the configured LLMProvider.
    Falls back to config settings if args are not supplied.
    """
    from config import get_settings
    s = get_settings()
    p = provider or s.llm_provider
    m = model or s.llm_model

    if p == "anthropic":
        key = api_key or s.anthropic_api_key
        return AnthropicProvider(api_key=key, model=m)
    if p == "openai":
        key = api_key or s.openai_api_key
        return OpenAIProvider(api_key=key, model=m)
    raise ValueError(f"Unknown llm_provider: {p!r}. Expected 'anthropic' or 'openai'.")
