"""
AgentState — shared state TypedDict for all DataMind LangGraph graphs.

State flows through every node. Nodes return partial dicts that are
merged by LangGraph's reducer (operator.add for list fields, last-write-wins
for scalars).
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    # ── Request context ───────────────────────────────────────────────────────
    request_type: str          # "scan" | "classify" | "quality" | "enrich" | "full"
    connector_id: str
    target: dict               # serialised ScanTarget

    # ── Sub-graph results (accumulated via operator.add) ──────────────────────
    scan_results:      Annotated[list[dict], operator.add]
    classifications:   Annotated[list[dict], operator.add]
    quality_scores:    Annotated[list[dict], operator.add]
    definitions:       Annotated[list[dict], operator.add]

    # ── HitL ──────────────────────────────────────────────────────────────────
    pending_reviews:   Annotated[list[dict], operator.add]
    review_responses:  Annotated[list[dict], operator.add]

    # ── SSE streaming ─────────────────────────────────────────────────────────
    # Each node appends a progress event; the API routes stream these to the client.
    events:            Annotated[list[dict], operator.add]

    # ── Orchestration control ─────────────────────────────────────────────────
    completed_steps:   Annotated[list[str], operator.add]   # steps that have finished
    iterations: int
    done: bool
    error: str | None


def initial_state(
    request_type: str,
    connector_id: str,
    target: dict | None = None,
) -> AgentState:
    """Return a fully initialised AgentState for a new run."""
    return AgentState(
        request_type=request_type,
        connector_id=connector_id,
        target=target or {"connector_id": connector_id},
        scan_results=[],
        classifications=[],
        quality_scores=[],
        definitions=[],
        pending_reviews=[],
        review_responses=[],
        events=[],
        completed_steps=[],
        iterations=0,
        done=False,
        error=None,
    )


def progress_event(step: str, message: str, data: dict | None = None) -> dict:
    """Build a progress event dict for SSE streaming."""
    import datetime
    return {
        "step": step,
        "message": message,
        "data": data or {},
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
