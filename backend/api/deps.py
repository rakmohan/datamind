"""
FastAPI dependency functions — injected into route handlers via Depends().

Routes never import AgentContext directly; they always receive it
through these dependencies so testing can override them cleanly.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

from agents.context import AgentContext
from catalog.store import CatalogStore


def get_ctx(request: Request) -> AgentContext:
    """Return the AgentContext stored on app.state."""
    ctx: AgentContext | None = getattr(request.app.state, "ctx", None)
    if ctx is None:
        raise HTTPException(status_code=503, detail="Service not ready — AgentContext not initialised")
    return ctx


def get_store(request: Request) -> CatalogStore:
    """Return the CatalogStore from the AgentContext."""
    return get_ctx(request).store


def get_graph(request: Request):
    """Return the compiled orchestrator graph (may be None if langgraph not installed)."""
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        raise HTTPException(
            status_code=503,
            detail="Agent graph not available — langgraph may not be installed",
        )
    return graph
