"""
ScanGraph — schema introspection sub-graph.

START → scan_node → diff_node → END
"""

from __future__ import annotations

from agents.context import AgentContext


def create_scan_graph(ctx: AgentContext):
    """Compile and return the scan sub-graph."""
    from langgraph.graph import END, START, StateGraph

    from agents.nodes.scan import make_diff_node, make_scan_node
    from agents.state import AgentState

    scan_node = make_scan_node(ctx)
    diff_node = make_diff_node(ctx)

    builder = StateGraph(AgentState)
    builder.add_node("scan", scan_node)
    builder.add_node("diff", diff_node)

    builder.add_edge(START, "scan")
    builder.add_edge("scan", "diff")
    builder.add_edge("diff", END)

    return builder.compile()
