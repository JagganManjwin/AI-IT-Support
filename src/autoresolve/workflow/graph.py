"""The two LangGraph graphs (ARCHITECTURE.md section 3). They share node functions and one state type."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from autoresolve.workflow.nodes import Nodes
from autoresolve.workflow.state import WorkflowState


def _route(state: WorkflowState) -> str:
    return state["route"]


def _add_tail(graph: Any, nodes: Nodes) -> None:
    """execute -> validate -> resolve | escalate, the same after a SAFE verdict and after an approval."""
    graph.add_node("execute", nodes.execute)
    graph.add_node("validate", nodes.validate)
    graph.add_node("resolve", nodes.resolve)
    graph.add_node("escalate", nodes.escalate)
    graph.add_conditional_edges("execute", _route, ["validate", "escalate"])
    graph.add_conditional_edges("validate", _route, ["resolve", "escalate"])
    graph.add_edge("resolve", END)
    graph.add_edge("escalate", END)


def build_main_graph(nodes: Nodes) -> Any:
    graph = StateGraph(WorkflowState)
    graph.add_node("collect_telemetry", nodes.collect_telemetry)
    graph.add_node("open_incident", nodes.open_incident)
    graph.add_node("retrieve_context", nodes.retrieve_context)
    graph.add_node("diagnose", nodes.diagnose)
    graph.add_node("govern", nodes.govern)
    graph.add_node("await_approval", nodes.await_approval)
    _add_tail(graph, nodes)
    graph.add_edge(START, "collect_telemetry")
    graph.add_edge("collect_telemetry", "open_incident")
    graph.add_edge("open_incident", "retrieve_context")
    graph.add_edge("retrieve_context", "diagnose")
    graph.add_edge("diagnose", "govern")
    graph.add_conditional_edges("govern", _route, ["execute", "await_approval", "escalate"])
    graph.add_edge("await_approval", END)
    return graph.compile()


def build_resume_graph(nodes: Nodes) -> Any:
    graph = StateGraph(WorkflowState)
    graph.add_node("approval_gate", nodes.approval_gate)
    _add_tail(graph, nodes)
    graph.add_edge(START, "approval_gate")
    graph.add_conditional_edges("approval_gate", _route, ["execute", "escalate"])
    return graph.compile()
