from __future__ import annotations

from pathlib import Path

from app.models.graph import GraphEdge, GraphSnapshot
from app.services import graph_builder as graph_builder_module
from app.services.bfs_traversal_engine_service import BFSTraversalEngine
from app.services.graph_builder import GraphBuilder


def test_call_edges_persist_and_bfs_runs_on_a_real_snapshot(
    monkeypatch, sqlite_session_factory, tmp_path: Path
) -> None:
    (tmp_path / "mod.py").write_text(
        "def leaf():\n    return 1\n\n"
        "def middle():\n    return leaf()\n\n"
        "def top():\n    return middle()\n\n"
        "def sibling():\n    return leaf()\n\n"
        "def unrelated():\n    return 0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(graph_builder_module, "SessionLocal", sqlite_session_factory)

    result = GraphBuilder().build(str(tmp_path))
    assert result["status"] == "ok"

    with sqlite_session_factory() as session:
        snapshot = session.query(GraphSnapshot).one()
        call_edges = (
            session.query(GraphEdge)
            .filter_by(snapshot_id=snapshot.id, relation="calls")
            .all()
        )
        pairs = {(edge.source, edge.target) for edge in call_edges}
        assert ("function:mod.py:middle", "function:mod.py:leaf") in pairs
        assert ("function:mod.py:top", "function:mod.py:middle") in pairs
        assert ("function:mod.py:sibling", "function:mod.py:leaf") in pairs
        assert call_edges[0].edge_data.get("call_count") == 1

        # Re-enables Task 1.5's previously blocked "integration on a real
        # snapshot" success criterion.
        analysis = BFSTraversalEngine().compute_impact_closure(
            ["function:mod.py:leaf"], call_edges, depth_limit=5
        )
        impacted = {
            node.target_symbol: node.distance for node in analysis.impacted_nodes
        }
        assert impacted == {
            "function:mod.py:middle": 1,
            "function:mod.py:sibling": 1,
            "function:mod.py:top": 2,
        }
        assert "function:mod.py:unrelated" not in impacted
