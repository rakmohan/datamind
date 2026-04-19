"""
EnrichGraph — business definition generation sub-graph.

START → rag_lookup → generate → await_review → save_definitions → END

await_review may interrupt the graph for user confirmation before
definitions are accepted into the catalog and indexed in Qdrant.
"""

from __future__ import annotations

from agents.context import AgentContext


def create_enrich_graph(ctx: AgentContext):
    """Compile and return the enrich sub-graph."""
    from langgraph.graph import END, START, StateGraph

    from agents.nodes.enrich import (
        make_await_review_node,
        make_generate_node,
        make_rag_lookup_node,
        make_save_definition_node,
    )
    from agents.state import AgentState

    rag_lookup_node      = make_rag_lookup_node(ctx)
    generate_node        = make_generate_node(ctx)
    await_review_node    = make_await_review_node(ctx)
    save_definition_node = make_save_definition_node(ctx)

    builder = StateGraph(AgentState)
    builder.add_node("rag_lookup",       rag_lookup_node)
    builder.add_node("generate",         generate_node)
    builder.add_node("await_review",     await_review_node)
    builder.add_node("save_definitions", save_definition_node)

    builder.add_edge(START, "rag_lookup")
    builder.add_edge("rag_lookup",       "generate")
    builder.add_edge("generate",         "await_review")
    builder.add_edge("await_review",     "save_definitions")
    builder.add_edge("save_definitions", END)

    return builder.compile()
