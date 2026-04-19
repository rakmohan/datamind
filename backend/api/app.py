"""
FastAPI application factory.

Creates the app with:
  - Lifespan: warms up AgentContext (connectors, catalog store, Qdrant, agent graphs)
  - CORS middleware
  - All route routers registered with prefixes
  - /health endpoint

Import `create_app()` from here; main.py calls it once at startup.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import get_settings
from logger import get_logger, setup_logging
from observability import setup_langsmith

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown lifecycle."""
    settings = get_settings()
    setup_logging(settings.log_level)
    setup_langsmith()

    # ── Startup ───────────────────────────────────────────────────────────────
    logger.info("datamind api starting up")

    # Build AgentContext (services + connectors + stores)
    from agents.context import AgentContext
    ctx = AgentContext.build()
    app.state.ctx = ctx

    # Ensure Qdrant collection exists (non-blocking — fails gracefully)
    try:
        await ctx.qdrant.ensure_collection()
    except Exception as exc:
        logger.warning("qdrant ensure_collection failed — continuing", error=str(exc))

    # Build orchestrator graph (non-blocking — fails gracefully if langgraph not installed)
    try:
        from agents.graphs.orchestrator_graph import create_orchestrator_graph
        app.state.graph = create_orchestrator_graph(ctx)
        logger.info("orchestrator graph compiled")
    except Exception as exc:
        app.state.graph = None
        logger.warning("orchestrator graph not compiled — agent routes unavailable", error=str(exc))

    logger.info("datamind api ready", port=settings.api_port)

    yield

    # ── Shutdown ──────────────────────────────────────────────────────────────
    logger.info("datamind api shutting down")
    await ctx.close()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="DataMind",
        description=(
            "Agentic data intelligence platform — "
            "catalog, privacy classification, quality scoring, and business definitions."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],       # tighten in production
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Route registration ────────────────────────────────────────────────────
    from api.routes.catalog     import router as catalog_router
    from api.routes.definitions import router as definitions_router
    from api.routes.privacy     import router as privacy_router
    from api.routes.quality     import router as quality_router
    from api.routes.scan        import router as scan_router

    app.include_router(scan_router,        prefix="/scan",        tags=["scan"])
    app.include_router(catalog_router,     prefix="/catalog",     tags=["catalog"])
    app.include_router(quality_router,     prefix="/quality",     tags=["quality"])
    app.include_router(privacy_router,     prefix="/privacy",     tags=["privacy"])
    app.include_router(definitions_router, prefix="/definitions",  tags=["definitions"])

    @app.get("/health", tags=["health"])
    async def health() -> dict:
        return {"status": "ok", "version": "0.1.0"}

    return app
