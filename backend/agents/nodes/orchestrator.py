"""
Orchestrator nodes.

PlanNode    — validates request and sets up routing
AnswerNode  — collects final results into a summary
"""

from __future__ import annotations

from agents.context import AgentContext
from agents.state import AgentState, progress_event
from logger import get_logger

logger = get_logger(__name__)

VALID_REQUEST_TYPES = {"scan", "classify", "quality", "enrich", "full"}


def make_plan_node(ctx: AgentContext):
    async def plan_node(state: AgentState) -> dict:
        request_type = state.get("request_type", "full")
        connector_id = state.get("connector_id", "")

        if request_type not in VALID_REQUEST_TYPES:
            return {
                "error": f"Unknown request_type: {request_type!r}. Valid: {VALID_REQUEST_TYPES}",
                "done": True,
            }

        if connector_id not in ctx.registry:
            return {
                "error": f"Connector '{connector_id}' not registered.",
                "done": True,
            }

        steps = _plan_steps(request_type)
        logger.info("plan_node", request_type=request_type, steps=steps)

        return {
            "events": [
                progress_event(
                    "plan",
                    f"Starting {request_type!r} pipeline: {' → '.join(steps)}",
                    data={"request_type": request_type, "steps": steps},
                )
            ],
        }

    return plan_node


def make_answer_node(ctx: AgentContext):
    async def answer_node(state: AgentState) -> dict:
        scan_results     = state.get("scan_results", [])
        classifications  = state.get("classifications", [])
        quality_scores   = state.get("quality_scores", [])
        definitions      = state.get("definitions", [])
        completed_steps  = state.get("completed_steps", [])
        error            = state.get("error")

        if error:
            logger.error("answer_node: pipeline failed", error=error)
            summary = {"status": "error", "error": error}
        else:
            summary = {
                "status":           "completed",
                "completed_steps":  list(set(completed_steps)),
                "scan":             {"tables": len(scan_results)},
                "classifications":  {"fields": len(classifications)},
                "quality":          {"tables": len(quality_scores)},
                "definitions":      {"generated": len(definitions)},
            }
            logger.info("answer_node: pipeline complete", **summary)

        return {
            "done": True,
            "events": [
                progress_event("answer", "Pipeline complete", data=summary)
            ],
        }

    return answer_node


# ── Routing helpers ───────────────────────────────────────────────────────────

def _plan_steps(request_type: str) -> list[str]:
    if request_type == "scan":
        return ["scan", "diff"]
    if request_type == "classify":
        return ["classify", "flag_review"]
    if request_type == "quality":
        return ["quality"]
    if request_type == "enrich":
        return ["rag_lookup", "generate", "await_review", "save_definitions"]
    # "full"
    return ["scan", "diff", "classify", "flag_review", "quality",
            "rag_lookup", "generate", "await_review", "save_definitions"]


def route_after_plan(state: AgentState) -> str:
    """
    Routing function called after plan_node.
    Returns the name of the first graph node to execute.
    """
    if state.get("error") or state.get("done"):
        return "answer"
    request_type = state.get("request_type", "full")
    first_steps = {
        "scan":     "scan",
        "classify": "classify",
        "quality":  "quality",
        "enrich":   "rag_lookup",
        "full":     "scan",
    }
    return first_steps.get(request_type, "answer")


def route_after_scan(state: AgentState) -> str:
    if state.get("error"):
        return "answer"
    request_type = state.get("request_type", "full")
    return "classify" if request_type == "full" else "answer"


def route_after_classify(state: AgentState) -> str:
    if state.get("error"):
        return "answer"
    request_type = state.get("request_type", "full")
    return "quality" if request_type == "full" else "answer"


def route_after_quality(state: AgentState) -> str:
    if state.get("error"):
        return "answer"
    request_type = state.get("request_type", "full")
    return "rag_lookup" if request_type == "full" else "answer"


def route_after_enrich(state: AgentState) -> str:
    return "answer"
