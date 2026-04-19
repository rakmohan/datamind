"""
Scan routes — trigger schema scans and stream progress via SSE.

POST /scan/{connector_id}
POST /scan/{connector_id}/{schema}
POST /scan/{connector_id}/{schema}/{table}

    Triggers the OrchestratorGraph and streams each node's progress events
    as Server-Sent Events (text/event-stream). The pipeline always runs to
    completion — HitL reviews are flagged as non-blocking progress events
    and resolved asynchronously via GET/PATCH /privacy/review.

GET  /scan/connectors
    List all registered connectors.
"""

from __future__ import annotations

import json
import uuid
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from agents.state import initial_state
from api.deps import get_ctx, get_graph
from logger import get_logger

router = APIRouter()
logger = get_logger(__name__)


# ── List connectors ───────────────────────────────────────────────────────────

@router.get("/connectors")
async def list_connectors(ctx=Depends(get_ctx)) -> list[dict]:
    """List all registered database connectors."""
    return ctx.registry.list_connectors()


# ── Trigger scan (SSE) ────────────────────────────────────────────────────────

@router.post("/{connector_id}")
async def scan_database(
    connector_id: str,
    request_type: str = Query(default="full", description="scan | classify | quality | enrich | full"),
    ctx=Depends(get_ctx),
    graph=Depends(get_graph),
) -> StreamingResponse:
    """
    Trigger a full pipeline run for a connector's entire database.
    Returns an SSE stream — each event is a JSON progress update.
    The pipeline always runs to completion; any HitL review items are
    surfaced as progress events and resolved separately.
    """
    return _sse_response(graph, connector_id, request_type, schema=None, table=None)


@router.post("/{connector_id}/{schema}")
async def scan_schema(
    connector_id: str,
    schema: str,
    request_type: str = Query(default="full"),
    ctx=Depends(get_ctx),
    graph=Depends(get_graph),
) -> StreamingResponse:
    """Trigger a pipeline run scoped to a single schema."""
    return _sse_response(graph, connector_id, request_type, schema=schema, table=None)


@router.post("/{connector_id}/{schema}/{table}")
async def scan_table(
    connector_id: str,
    schema: str,
    table: str,
    request_type: str = Query(default="full"),
    ctx=Depends(get_ctx),
    graph=Depends(get_graph),
) -> StreamingResponse:
    """Trigger a pipeline run scoped to a single table."""
    return _sse_response(graph, connector_id, request_type, schema=schema, table=table)


# ── SSE helpers ───────────────────────────────────────────────────────────────

def _sse_response(
    graph,
    connector_id: str,
    request_type: str,
    schema: str | None,
    table: str | None,
) -> StreamingResponse:
    thread_id = str(uuid.uuid4())
    state = initial_state(
        request_type=request_type,
        connector_id=connector_id,
        target={
            "connector_id": connector_id,
            "schema": schema,
            "table": table,
        },
    )
    config = {"configurable": {"thread_id": thread_id}}

    async def event_stream() -> AsyncGenerator[str, None]:
        yield _sse("start", {"thread_id": thread_id, "status": "started"})

        pending_review_count = 0

        try:
            async for chunk in graph.astream(state, config=config, stream_mode="updates"):
                for node_name, node_output in chunk.items():
                    if not isinstance(node_output, dict):
                        continue

                    # Stream each progress event from the node
                    for event in node_output.get("events", []):
                        yield _sse("progress", event)

                    # Track review count across all nodes
                    reviews = node_output.get("pending_reviews", [])
                    if reviews:
                        pending_review_count = len(reviews)
                        yield _sse("review_flagged", {
                            "pending_review_count": pending_review_count,
                            "message": (
                                f"{pending_review_count} field(s) flagged for review. "
                                "Resolve via GET /privacy/review or the Privacy tab."
                            ),
                        })

        except Exception as exc:
            logger.error("scan SSE stream error", error=str(exc))
            yield _sse("error", {"message": str(exc)})

        yield _sse("done", {
            "thread_id": thread_id,
            "status": "complete",
            "pending_review_count": pending_review_count,
        })

    return StreamingResponse(event_stream(), media_type="text/event-stream")


def _sse(event_type: str, data: dict) -> str:
    """Format a single SSE message."""
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"
