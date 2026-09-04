from __future__ import annotations

import time

import pytest

from app.services.bfs_traversal_engine_service import (
    BFSTraversalEngine,
    ImpactAnalysis,
)
from app.services.confidence_calculator_service import ConfidenceCalculator


@pytest.fixture
def engine() -> BFSTraversalEngine:
    return BFSTraversalEngine()


def _chain(length: int) -> dict[str, list[str]]:
    """Reverse adjacency for f0 <- f1 <- f2 <- ... (f{i+1} calls f{i})."""
    return {f"f{i}": [f"f{i + 1}"] for i in range(length - 1)}


def _fanout(depth: int, width: int) -> dict[str, list[str]]:
    """Reverse adjacency where every node has `width` direct callers."""
    graph: dict[str, list[str]] = {}
    frontier = ["root"]
    counter = 0
    for _ in range(depth):
        next_frontier: list[str] = []
        for node in frontier:
            callers = []
            for _ in range(width):
                counter += 1
                caller = f"n{counter}"
                callers.append(caller)
                next_frontier.append(caller)
            graph[node] = callers
        frontier = next_frontier
    return graph


class TestBFSAlgorithm:
    def test_linear_chain_full_depth(self, engine: BFSTraversalEngine) -> None:
        result = engine.compute_impact_closure(["f0"], _chain(6), depth_limit=5)
        assert isinstance(result, ImpactAnalysis)
        by_target = {n.target_symbol: n for n in result.impacted_nodes}
        assert set(by_target) == {"f1", "f2", "f3", "f4", "f5"}
        assert by_target["f1"].distance == 1
        assert by_target["f5"].distance == 5
        assert all(n.source_symbol == "f0" for n in result.impacted_nodes)

    def test_depth_limit_truncates_traversal(self, engine: BFSTraversalEngine) -> None:
        result = engine.compute_impact_closure(["f0"], _chain(10), depth_limit=2)
        assert {n.target_symbol for n in result.impacted_nodes} == {"f1", "f2"}
        assert result.statistics["max_distance"] == 2

    def test_confidence_matches_calculator(self, engine: BFSTraversalEngine) -> None:
        calc = ConfidenceCalculator()
        result = engine.compute_impact_closure(["f0"], _chain(6), depth_limit=5)
        for node in result.impacted_nodes:
            assert node.confidence == calc.calculate_confidence(node.distance)

    def test_cycle_does_not_loop_forever(self, engine: BFSTraversalEngine) -> None:
        graph = {"a": ["b"], "b": ["a"]}  # a calls b, b calls a
        result = engine.compute_impact_closure(["a"], graph, depth_limit=5)
        assert {n.target_symbol for n in result.impacted_nodes} == {"b"}
        assert result.impacted_nodes[0].distance == 1

    def test_self_loop_is_ignored(self, engine: BFSTraversalEngine) -> None:
        result = engine.compute_impact_closure(["a"], {"a": ["a", "b"]}, depth_limit=5)
        assert {n.target_symbol for n in result.impacted_nodes} == {"b"}

    def test_diamond_keeps_shortest_distance_once(self, engine: BFSTraversalEngine) -> None:
        # reverse adjacency: a <- b, a <- c, b <- d, c <- d
        graph = {"a": ["b", "c"], "b": ["d"], "c": ["d"]}
        result = engine.compute_impact_closure(["a"], graph, depth_limit=5)
        d_nodes = [n for n in result.impacted_nodes if n.target_symbol == "d"]
        assert len(d_nodes) == 1
        assert d_nodes[0].distance == 2

    def test_missing_changed_function_is_skipped(self, engine: BFSTraversalEngine) -> None:
        result = engine.compute_impact_closure(["ghost"], {"a": ["b"]}, depth_limit=3)
        assert result.impacted_nodes == []
        assert result.statistics["changed_symbols_missing"] == ["ghost"]
        assert result.statistics["changed_symbols_in_graph"] == 0

    def test_multiple_changed_functions_tracked_by_source(
        self, engine: BFSTraversalEngine
    ) -> None:
        graph = {"a": ["x"], "b": ["y"]}
        result = engine.compute_impact_closure(["a", "b"], graph, depth_limit=2)
        pairs = {(n.source_symbol, n.target_symbol) for n in result.impacted_nodes}
        assert pairs == {("a", "x"), ("b", "y")}

    def test_input_is_deduped_and_order_preserved(self, engine: BFSTraversalEngine) -> None:
        result = engine.compute_impact_closure(["a", "a", "b"], {"a": ["x"]}, depth_limit=1)
        assert result.changed_symbols == ["a", "b"]

    def test_negative_depth_limit_rejected(self, engine: BFSTraversalEngine) -> None:
        with pytest.raises(ValueError):
            engine.compute_impact_closure(["a"], {"a": ["b"]}, depth_limit=-1)

    def test_empty_changed_list_returns_empty_closure(
        self, engine: BFSTraversalEngine
    ) -> None:
        result = engine.compute_impact_closure([], {"a": ["b"]}, depth_limit=3)
        assert result.changed_symbols == []
        assert result.impacted_nodes == []

    def test_depth_limit_zero_yields_no_impact(self, engine: BFSTraversalEngine) -> None:
        result = engine.compute_impact_closure(["f0"], _chain(4), depth_limit=0)
        assert result.impacted_nodes == []


class _Edge:
    def __init__(self, source: str, target: str, relation: str, edge_data=None) -> None:
        self.source = source
        self.target = target
        self.relation = relation
        self.edge_data = edge_data or {}


class TestGraphEdgeInput:
    def test_only_propagating_relations_are_followed(
        self, engine: BFSTraversalEngine
    ) -> None:
        edges = [
            _Edge("file:x", "function:x:a", "defines"),  # structural -> ignored
            _Edge("function:x:b", "function:x:a", "calls"),  # followed
        ]
        result = engine.compute_impact_closure(
            ["function:x:a"], edges, depth_limit=3
        )
        assert {n.target_symbol for n in result.impacted_nodes} == {"function:x:b"}

    def test_call_frequency_pulled_from_edge_data(
        self, engine: BFSTraversalEngine
    ) -> None:
        edges = [_Edge("b", "a", "calls", {"call_count": 7})]
        result = engine.compute_impact_closure(["a"], edges, depth_limit=2)
        assert result.impacted_nodes[0].call_frequency == 7

    def test_snapshot_like_object_exposing_edges(
        self, engine: BFSTraversalEngine
    ) -> None:
        class _Snapshot:
            edges = [_Edge("b", "a", "calls")]

        result = engine.compute_impact_closure(["a"], _Snapshot(), depth_limit=2)
        assert {n.target_symbol for n in result.impacted_nodes} == {"b"}


class TestPerformance:
    def test_large_graph_completes_under_two_seconds(
        self, engine: BFSTraversalEngine
    ) -> None:
        graph = _fanout(depth=5, width=6)  # 9330 nodes, all reached at depth <= 5
        assert len(graph) + sum(len(v) for v in graph.values()) > 5000
        start = time.perf_counter()
        result = engine.compute_impact_closure(["root"], graph, depth_limit=5)
        elapsed = time.perf_counter() - start
        assert elapsed < 2.0
        assert result.statistics["max_distance"] == 5
        assert result.statistics["impacted_symbols_total"] == 6 + 36 + 216 + 1296 + 7776
