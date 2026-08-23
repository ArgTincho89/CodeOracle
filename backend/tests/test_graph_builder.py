from __future__ import annotations

from pathlib import Path
import subprocess

from app.models.graph import CodeNode, GraphEdge, GraphSnapshot, RepositoryRecord
from app.services import graph_builder as graph_builder_module
from app.services.graph_builder import GraphBuilder


def test_graph_build_persists_nodes_and_edges(monkeypatch, sqlite_session_factory, tmp_path: Path) -> None:
    source = tmp_path / "checkout.py"
    source.write_text(
        "import requests\nAPI_URL = 'https://payments.example.test'\n\nclass Checkout:\n    def submit(self):\n        return requests.get(API_URL)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(graph_builder_module, "SessionLocal", sqlite_session_factory)

    result = GraphBuilder().build(str(tmp_path))

    assert result["status"] == "ok"
    assert any(node["type"] == "function" for node in result["nodes"])
    assert any(dep["name"] == "requests" for dep in result["external_dependencies"])
    assert any(dep["kind"] == "api" for dep in result["external_dependencies"])
    with sqlite_session_factory() as session:
        repository = session.query(RepositoryRecord).one()
        assert session.query(CodeNode).filter_by(repository_id=repository.id).count() >= 4
        assert session.query(GraphEdge).filter_by(repository_id=repository.id).count() >= 3


def test_graph_snapshots_are_commit_scoped_and_idempotent(
    monkeypatch, sqlite_session_factory, git_repository: Path
) -> None:
    source = git_repository / "module.py"
    source.write_text("def first():\n    return 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    first_sha = _git_output(git_repository, "rev-parse", "HEAD")
    source.write_text("def second():\n    return 2\n", encoding="utf-8")
    _commit(git_repository, "second")
    second_sha = _git_output(git_repository, "rev-parse", "HEAD")
    monkeypatch.setattr(graph_builder_module, "SessionLocal", sqlite_session_factory)

    first = GraphBuilder().build(str(git_repository), "project-1", first_sha)
    repeated = GraphBuilder().build(str(git_repository), "project-1", first_sha)
    second = GraphBuilder().build(str(git_repository), "project-1", second_sha)

    assert first["commit_sha"] == first_sha
    assert repeated["nodes"] == first["nodes"]
    assert second["commit_sha"] == second_sha
    assert {node["label"] for node in first["nodes"]} != {node["label"] for node in second["nodes"]}
    with sqlite_session_factory() as session:
        assert session.query(GraphSnapshot).count() == 2
        assert session.query(CodeNode).count() == len(second["nodes"]) + len(first["nodes"])


def test_historical_graph_build_preserves_active_checkout(
    monkeypatch, sqlite_session_factory, git_repository: Path
) -> None:
    source = git_repository / "module.py"
    source.write_text("committed = 1\n", encoding="utf-8")
    _commit(git_repository, "committed")
    commit_sha = _git_output(git_repository, "rev-parse", "HEAD")
    source.write_text("uncommitted = 2\n", encoding="utf-8")
    before_content = source.read_text(encoding="utf-8")
    before_status = _git_output(git_repository, "status", "--porcelain")
    monkeypatch.setattr(graph_builder_module, "SessionLocal", sqlite_session_factory)

    GraphBuilder().build(str(git_repository), "project-1", commit_sha)

    assert source.read_text(encoding="utf-8") == before_content
    assert _git_output(git_repository, "status", "--porcelain") == before_status


def _commit(repository: Path, message: str) -> None:
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", message, "-q"], check=True, capture_output=True, text=True)


def _git_output(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True).stdout.strip()
