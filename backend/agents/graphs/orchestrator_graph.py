"""
OrchestratorGraph — top-level DataMind agent graph.

Routes to sub-graphs based on request_type:

  "scan"     → scan → diff → answer
  "classify" → classify → flag_review → answer
  "quality"  → quality → answer
  "enrich"   → rag_lookup → generate → await_review → save_definitions → answer
  "full"     → scan → diff → classify → flag_review
             → quality → rag_lookup → generate → await_review
             → save_definitions → answer

Each step is a separate LangGraph node that calls into the service layer.
HitL is non-blocking — flag_review_node writes ReviewItems to the catalog
and emits a progress event, but does NOT interrupt the graph. The pipeline
always runs to completion. Reviews are resolved asynchronously via the
REST API, Streamlit UI, or MCP tool list_pending_reviews.
"""

from __future__ import annotations

from agents.context import AgentContext


def create_orchestrator_graph(ctx: AgentContext, checkpointer=None):
    """
    Compile and return the full orchestrator graph.

    Args:
        ctx:          AgentContext with all service dependencies.
        checkpointer: Optional LangGraph checkpointer for multi-turn state.
                      Not required for HitL — reviews are non-blocking.
    """
    from langgraph.graph import END, START, StateGraph

    from agents.nodes.classify import make_classify_node, make_flag_review_node
    from agents.nodes.enrich import (
        make_await_review_node,
        make_generate_node,
        make_rag_lookup_node,
        make_save_definition_node,
    )
    from agents.nodes.orchestrator import (
        make_answer_node,
        make_plan_node,
        route_after_classify,
        route_after_enrich,
        route_after_plan,
        route_after_quality,
        route_after_scan,
    )
    from agents.nodes.quality import make_quality_node
    from agents.nodes.scan import make_diff_node, make_scan_node
    from agents.state import AgentState

    builder = StateGraph(AgentState)

    # ── Register all nodes ────────────────────────────────────────────────────
    builder.add_node("plan",             make_plan_node(ctx))
    builder.add_node("scan",             make_scan_node(ctx))
    builder.add_node("diff",             make_diff_node(ctx))
    builder.add_node("classify",         make_classify_node(ctx))
    builder.add_node("flag_review",      make_flag_review_node(ctx))
    builder.add_node("quality",          make_quality_node(ctx))
    builder.add_node("rag_lookup",       make_rag_lookup_node(ctx))
    builder.add_node("generate",         make_generate_node(ctx))
    builder.add_node("await_review",     make_await_review_node(ctx))
    builder.add_node("save_definitions", make_save_definition_node(ctx))
    builder.add_node("answer",           make_answer_node(ctx))

    # ── Edges ─────────────────────────────────────────────────────────────────
    builder.add_edge(START, "plan")

    # After plan: route to first step based on request_type
    builder.add_conditional_edges(
        "plan",
        route_after_plan,
        {
            "scan":      "scan",
            "classify":  "classify",
            "quality":   "quality",
            "rag_lookup":"rag_lookup",
            "answer":    "answer",
        },
    )

    # Scan pipeline
    builder.add_edge("scan", "diff")
    builder.add_conditional_edges(
        "diff",
        route_after_scan,
        {"classify": "classify", "answer": "answer"},
    )

    # Classify pipeline
    builder.add_edge("classify", "flag_review")
    builder.add_conditional_edges(
        "flag_review",
        route_after_classify,
        {"quality": "quality", "answer": "answer"},
    )

    # Quality pipeline
    builder.add_conditional_edges(
        "quality",
        route_after_quality,
        {"rag_lookup": "rag_lookup", "answer": "answer"},
    )

    # Enrich pipeline
    builder.add_edge("rag_lookup",       "generate")
    builder.add_edge("generate",         "await_review")
    builder.add_edge("await_review",     "save_definitions")
    builder.add_conditional_edges(
        "save_definitions",
        route_after_enrich,
        {"answer": "answer"},
    )

    # Terminal
    builder.add_edge("answer", END)

    return builder.compile(checkpointer=checkpointer)
