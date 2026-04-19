"""
QualityGraph — table-level quality scoring sub-graph.

START → quality_node → END
"""

from __future__ import annotations

from agents.context import AgentContext


def create_quality_graph(ctx: AgentContext):
    """Compile and return the quality sub-graph."""
    from langgraph.graph import END, START, StateGraph

    from agents.nodes.quality import make_quality_node
    from agents.state import AgentState

    quality_node = make_quality_node(ctx)

    builder = StateGraph(AgentState)
    builder.add_node("quality", quality_node)

    builder.add_edge(START, "quality")
    builder.add_edge("quality", END)

    return builder.compile()
