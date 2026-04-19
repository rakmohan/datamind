"""
Observability setup for DataMind.

LangSmith tracing:
  - LangGraph reads LANGCHAIN_TRACING_V2 and LANGCHAIN_API_KEY at import time.
  - Call setup_langsmith() once at application startup before any graph is compiled.
  - When enabled, every graph.invoke() / graph.astream() is automatically traced.

What gets captured:
  Run    — each LLM call, tool execution: tokens, latency, input/output
  Trace  — full agent invocation: all nodes, total cost, total latency
  Thread — multi-turn session: all traces grouped by thread_id
"""

from __future__ import annotations

import os

from config import get_settings
from logger import get_logger

logger = get_logger(__name__)


def setup_langsmith() -> None:
    """
    Bootstrap LangSmith environment variables.
    Must be called before any LangGraph graph is compiled.
    No-op if langsmith_tracing=False or api key is missing.
    """
    settings = get_settings()

    if not settings.langsmith_tracing or not settings.langsmith_api_key:
        logger.info("langsmith tracing disabled")
        return

    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_API_KEY"]     = settings.langsmith_api_key
    os.environ["LANGCHAIN_PROJECT"]     = settings.langsmith_project

    logger.info(
        "langsmith tracing enabled",
        project=settings.langsmith_project,
    )
