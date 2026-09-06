"""BFS transitive impact traversal for QA Oracle Phase 1.

Given a set of changed functions and a dependency graph, compute the functions
transitively impacted by the change: breadth-first, bounded by a depth limit,
with per-hop confidence decay delegated to :class:`ConfidenceCalculator`
(Task 1.4).

The engine is graph-source agnostic.  ``dependency_graph`` may be:

* a mapping ``{callee: [caller, ...]}`` already in *reverse* orientation
  (callee -> its direct callers).  Callers may be bare strings or
  ``(caller, edge_data)`` tuples; or
* an object exposing ``.edges`` (e.g. a ``GraphSnapshot``), or a plain iterable
  of edge-like objects with ``source`` / ``target`` / ``relation`` attributes,
  in *forward* orientation (caller -> callee).  The reverse index is built from
  the edges whose ``relation`` is in :data:`PROPAGATING_RELATIONS`.

NOTE (Phase 1 gap): CodeOracle's current ``GraphBuilder`` emits only structural
edges (``contains`` / ``defines`` / ``imports`` / ``depends_on``); it does not
yet extract function-call edges.  Running this engine against a real snapshot
therefore yields no impacted callers until call-site extraction lands
(Task 1.5a).  The algorithm, cycle-safety and confidence decay are fully
exercised here with explicit graphs.
"""

from __future__ import annotations

import logging
import time
from collections import deque, namedtuple
from typing import Any, Mapping, Sequence

from app.services.confidence_calculator_service import ConfidenceCalculator

logger = logging.getLogger(__name__)

#: Edge relations that propagate impact from callee to caller.  Structural
#: relations (``defines``, ``contains``, ``imports``, ``depends_on``) are not
#: traversed.
PROPAGATING_RELATIONS = frozenset({"calls", "invokes", "uses", "references"})

ImpactNode = namedtuple(
    "ImpactNode",
    ["source_symbol", "target_symbol", "distance", "confidence", "call_frequency"],
)

ImpactAnalysis = namedtuple(
    "ImpactAnalysis",
    ["changed_symbols", "impacted_nodes", "statistics"],
)


class BFSTraversalEngine:
    """Compute the transitive impact closure of a set of changed symbols.

    Parameters
    ----------
    graph_builder:
        The shared ``GraphBuilder`` (retained for the design's dependency
        contract; graph data is passed explicitly to
        :meth:`compute_impact_closure`, not fetched here).
    confidence_calculator:
        Confidence scorer for per-hop decay.  Defaults to a fresh
        :class:`ConfidenceCalculator`.
    """

    def __init__(
        self,
        graph_builder: Any = None,
        *,
        confidence_calculator: ConfidenceCalculator | None = None,
    ) -> None:
        self.graph_builder = graph_builder
        self._confidence = confidence_calculator or ConfidenceCalculator()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def compute_impact_closure(
        self,
        changed_functions: Sequence[str],
        dependency_graph: Any,
        depth_limit: int = 5,
    ) -> ImpactAnalysis:
        """Return the transitive impact closure for *changed_functions*.

        Parameters
        ----------
        changed_functions:
            Identifiers of the symbols that changed (order preserved, deduped).
        dependency_graph:
            Reverse adjacency mapping, a ``GraphSnapshot``-like object, or an
            iterable of edge-like objects (see the module docstring).
        depth_limit:
            Maximum hop distance from a changed symbol (``>= 0``).

        Returns
        -------
        ImpactAnalysis
            ``changed_symbols`` (normalized input), ``impacted_nodes`` (sorted by
            distance then symbol), and a ``statistics`` dict.
        """
        if depth_limit < 0:
            raise ValueError("depth_limit must be non-negative")

        reverse_index = self._as_reverse_index(dependency_graph)
        known_nodes = self._known_nodes(dependency_graph, reverse_index)

        changed = list(dict.fromkeys(changed_functions))
        missing = [fn for fn in changed if fn not in known_nodes]
        for fn in missing:
            logger.warning(
                "changed function %r not found in dependency graph; skipping", fn
            )

        impacted: dict[tuple[str, str], ImpactNode] = {}
        nodes_visited = 0
        max_distance = 0
        started = time.perf_counter()

        for origin in changed:
            visited = {origin}
            queue: deque[tuple[str, int]] = deque([(origin, 0)])
            while queue:
                current, distance = queue.popleft()
                if distance >= depth_limit:
                    continue
                for caller, edge_data in reverse_index.get(current, ()):
                    if caller == origin or caller in visited:
                        continue
                    visited.add(caller)
                    next_distance = distance + 1
                    max_distance = max(max_distance, next_distance)
                    key = (origin, caller)
                    existing = impacted.get(key)
                    if existing is None or next_distance < existing.distance:
                        impacted[key] = ImpactNode(
                            source_symbol=origin,
                            target_symbol=caller,
                            distance=next_distance,
                            confidence=self._confidence.calculate_confidence(next_distance),
                            call_frequency=self._call_frequency(edge_data),
                        )
                    queue.append((caller, next_distance))
            nodes_visited += len(visited)

        impacted_nodes = sorted(
            impacted.values(),
            key=lambda n: (n.distance, n.source_symbol, n.target_symbol),
        )
        statistics = {
            "changed_symbols_total": len(changed),
            "changed_symbols_in_graph": len(changed) - len(missing),
            "changed_symbols_missing": missing,
            "impacted_symbols_total": len(impacted_nodes),
            "max_distance": max_distance,
            "nodes_visited": nodes_visited,
            "depth_limit": depth_limit,
            "elapsed_seconds": round(time.perf_counter() - started, 6),
        }
        return ImpactAnalysis(
            changed_symbols=changed,
            impacted_nodes=impacted_nodes,
            statistics=statistics,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _as_reverse_index(self, graph: Any) -> dict[str, list[tuple[str, Any]]]:
        """Normalize any accepted graph form to ``{callee: [(caller, data)]}``."""
        if isinstance(graph, Mapping):
            reverse: dict[str, list[tuple[str, Any]]] = {}
            for callee, callers in graph.items():
                normalized: list[tuple[str, Any]] = []
                for caller in callers:
                    if isinstance(caller, tuple):
                        normalized.append(
                            (caller[0], caller[1] if len(caller) > 1 else {})
                        )
                    else:
                        normalized.append((caller, {}))
                reverse[callee] = normalized
            return reverse

        edges = getattr(graph, "edges", graph)
        reverse = {}
        for edge in edges:
            relation = getattr(edge, "relation", None)
            if relation is not None and relation not in PROPAGATING_RELATIONS:
                continue
            source = getattr(edge, "source")
            target = getattr(edge, "target")
            edge_data = getattr(edge, "edge_data", {}) or {}
            reverse.setdefault(target, []).append((source, edge_data))
        return reverse

    @staticmethod
    def _known_nodes(
        graph: Any, reverse_index: Mapping[str, list[tuple[str, Any]]]
    ) -> set[str]:
        nodes: set[str] = set(reverse_index.keys())
        for callers in reverse_index.values():
            for caller, _ in callers:
                nodes.add(caller)
        snapshot_nodes = None if isinstance(graph, Mapping) else getattr(graph, "nodes", None)
        if snapshot_nodes is not None:
            for node in snapshot_nodes:
                node_id = getattr(node, "node_id", getattr(node, "id", None))
                if isinstance(node_id, str):
                    nodes.add(node_id)
        return nodes

    @staticmethod
    def _call_frequency(edge_data: Any) -> Any:
        if not isinstance(edge_data, Mapping):
            return None
        for key in ("call_count", "call_frequency", "weight", "count"):
            if key in edge_data:
                return edge_data[key]
        return None


def serialize_impact_analysis(analysis: "ImpactAnalysis | dict[str, Any]") -> dict[str, Any]:
    """JSON-friendly dict for an :class:`ImpactAnalysis` (pass a dict through)."""
    if isinstance(analysis, dict):
        return analysis
    return {
        "changed_symbols": list(analysis.changed_symbols),
        "impacted_nodes": [dict(node._asdict()) for node in analysis.impacted_nodes],
        "statistics": dict(analysis.statistics),
    }


def deserialize_impact_analysis(payload: dict[str, Any]) -> "ImpactAnalysis":
    """Inverse of :func:`serialize_impact_analysis`."""
    return ImpactAnalysis(
        changed_symbols=list(payload.get("changed_symbols", [])),
        impacted_nodes=[ImpactNode(**node) for node in payload.get("impacted_nodes", [])],
        statistics=dict(payload.get("statistics", {})),
    )


__all__ = [
    "BFSTraversalEngine",
    "ImpactAnalysis",
    "ImpactNode",
    "PROPAGATING_RELATIONS",
    "serialize_impact_analysis",
    "deserialize_impact_analysis",
]
