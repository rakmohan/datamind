"""
ClassifyGraph — semantic type + privacy classification sub-graph.

START → classify_node → flag_review_node → END

flag_review_node may interrupt the graph for HitL confirmation of
HIGHLY_SENSITIVE / PHI fields before continuing.
"""

from __future__ import annotations

from agents.context import AgentContext


def create_classify_graph(ctx: AgentContext):
    """Compile and return the classify sub-graph."""
    from langgraph.graph import END, START, StateGraph

    from agents.nodes.classify import make_classify_node, make_flag_review_node
    from agents.state import AgentState

    classify_node    = make_classify_node(ctx)
    flag_review_node = make_flag_review_node(ctx)

    builder = StateGraph(AgentState)
    builder.add_node("classify",    classify_node)
    builder.add_node("flag_review", flag_review_node)

    builder.add_edge(START, "classify")
    builder.add_edge("classify", "flag_review")
    builder.add_edge("flag_review", END)

    return builder.compile()
