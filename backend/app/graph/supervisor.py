from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from backend.app.graph.state import CBAMState
from backend.app.graph.subgraph_audit_export import build_audit_export_subgraph
from backend.app.graph.subgraph_ingestion import build_ingestion_subgraph
from backend.app.graph.subgraph_precursor import build_precursor_subgraph


def _supervisor_route(state: CBAMState) -> str:
    if state.get("is_cbam_covered") is False:
        return "done"
    return "precursor"


def build_supervisor_graph():
    """Compile the 6-layer LangGraph Supervisor orchestrating all 3 Sub-Graphs."""
    ingestion_sg = build_ingestion_subgraph()
    precursor_sg = build_precursor_subgraph()
    audit_export_sg = build_audit_export_subgraph()

    def run_ingestion(state: CBAMState) -> dict:
        trace = list(state.get("agent_trace", []))
        trace.append("supervisor: dispatching Sub-Graph 1 (Ingestion & SI Normalization)")
        result = ingestion_sg.invoke({**state, "agent_trace": trace})
        return result

    def run_precursor(state: CBAMState) -> dict:
        trace = list(state.get("agent_trace", []))
        trace.append("supervisor: dispatching Sub-Graph 2 (Precursor BOM & Chase)")
        result = precursor_sg.invoke({**state, "agent_trace": trace})
        return result

    def run_audit_export(state: CBAMState) -> dict:
        trace = list(state.get("agent_trace", []))
        trace.append("supervisor: dispatching Sub-Graph 3 (Physics/Finance/Audit/Export)")
        result = audit_export_sg.invoke({**state, "agent_trace": trace})
        return result

    graph = StateGraph(CBAMState)
    graph.add_node("ingestion_subgraph", run_ingestion)
    graph.add_node("precursor_subgraph", run_precursor)
    graph.add_node("audit_export_subgraph", run_audit_export)

    graph.add_edge(START, "ingestion_subgraph")
    graph.add_conditional_edges(
        "ingestion_subgraph",
        _supervisor_route,
        {"precursor": "precursor_subgraph", "done": END},
    )
    graph.add_edge("precursor_subgraph", "audit_export_subgraph")
    graph.add_edge("audit_export_subgraph", END)

    return graph.compile()


supervisor_graph = build_supervisor_graph()
