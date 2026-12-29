import pytest

from engine.graph import WorkflowGraph


def _graph(nodes: str, edges: list[tuple]) -> WorkflowGraph:
    return WorkflowGraph.from_definition({
        "nodes": [{"id": n, "type": "code"} for n in nodes],
        "edges": [{"source": s, "target": t, "condition": c} for s, t, c in edges],
    })


def test_next_nodes_follows_matching_branch_and_unconditional_edges():
    graph = _graph("abcd", [("a", "b", "true"), ("a", "c", "false"), ("a", "d", None)])
    assert graph.next_nodes("a", "true") == ["b", "d"]
    assert graph.next_nodes("a", "false") == ["c", "d"]
    assert graph.next_nodes("a") == ["d"]


def test_cycle_is_rejected():
    with pytest.raises(ValueError, match="cycle"):
        _graph("ab", [("a", "b", None), ("b", "a", None)])


def test_unknown_edge_target_is_rejected():
    with pytest.raises(ValueError, match="unknown target"):
        _graph("a", [("a", "missing", None)])
