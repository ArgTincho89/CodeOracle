from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.models.graph import GraphSnapshot
from app.services import project_registry as project_registry_module


def test_commit_detail_reports_persisted_artifact_availability(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def first():\n    return 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")

    response = client.get(f"/api/projects/{project['project_id']}/commits/{sha}")

    assert response.status_code == 200
    assert response.json()["commit"]["sha"] == sha
    assert response.json()["analysis"] == {"available": False, "status": None, "completeness": None}
    assert response.json()["graph"] == {"available": False, "status": None, "completeness": None}


def test_history_endpoint_returns_bounded_pages_and_continuation_metadata(
    monkeypatch, tmp_path: Path, git_repository: Path,
) -> None:
    source = git_repository / "module.py"
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)

    for index in range(3):
        source.write_text(f"value = {index}\n", encoding="utf-8")
        _commit(git_repository, f"commit {index}")

    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    assert client.post(f"/api/projects/history/ingest?project_id={project['project_id']}").status_code == 200

    first = client.get("/api/projects/history", params={"project_id": project["project_id"], "limit": 2})
    second = client.get("/api/projects/history", params={"project_id": project["project_id"], "limit": 2, "offset": 2})

    assert first.status_code == second.status_code == 200
    assert len(first.json()["history"]) == 2
    assert first.json()["total_commits"] == 3
    assert first.json()["has_more"] is True
    assert first.json()["next_offset"] == 2
    assert len(second.json()["history"]) == 1
    assert second.json()["has_more"] is False


def test_compare_same_project_and_noop_are_bounded(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def first():\n    return 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    first_sha = _git(git_repository, "rev-parse", "HEAD")
    source.write_text("def second():\n    return 2\n", encoding="utf-8")
    _commit(git_repository, "second")
    second_sha = _git(git_repository, "rev-parse", "HEAD")
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")
    registry = registry_type(tmp_path / "data")
    registry.build_commit_graph(project["project_id"], first_sha)
    registry.build_commit_graph(project["project_id"], second_sha)
    latest = client.get(f"/api/projects/{project['project_id']}/graph")

    response = client.get(f"/api/projects/{project['project_id']}/commits/compare", params={"from_commit_sha": first_sha, "to_commit_sha": second_sha, "limit": 1})
    noop = client.get(f"/api/projects/{project['project_id']}/compare", params={"base_sha": first_sha, "target_sha": first_sha})

    assert response.status_code == 200
    assert response.json()["completeness"] == "complete"
    assert response.json()["truncated"] is True
    assert latest.status_code == 200
    assert latest.json()["commit_sha"] == second_sha
    assert noop.status_code == 200
    assert all(not noop.json()[category]["added"] and not noop.json()[category]["removed"] and not noop.json()[category]["changed"] for category in ("files", "nodes", "edges"))


def test_compare_rejects_missing_and_partial_snapshots(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")

    missing = client.get(f"/api/projects/{project['project_id']}/compare", params={"base_sha": sha, "target_sha": sha})
    registry = registry_type(tmp_path / "data")
    registry.build_commit_graph(project["project_id"], sha)
    with registry.session_factory() as session:
        snapshot = session.query(GraphSnapshot).one()
        snapshot.completeness = "partial"
        session.commit()
    partial = client.get(f"/api/projects/{project['project_id']}/compare", params={"base_sha": sha, "target_sha": sha})

    assert missing.status_code == 409
    assert missing.json()["detail"]["code"] == "snapshot_unavailable"
    assert partial.status_code == 409
    assert partial.json()["detail"]["code"] == "snapshot_incomplete"


def test_compare_does_not_cross_project_boundaries(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.name", "Test Author")
    _git(other, "config", "user.email", "test@example.com")
    (other / "other.py").write_text("value = 1\n", encoding="utf-8")
    _commit(other, "other")
    other_sha = _git(other, "rev-parse", "HEAD")
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]

    response = client.get(f"/api/projects/{project['project_id']}/compare", params={"base_sha": other_sha, "target_sha": other_sha})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "commit_not_found"


def test_graph_and_history_reads_honor_collection_limits(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    for index in range(4):
        (git_repository / f"module{index}.py").write_text(f"def function{index}():\n    return {index}\n", encoding="utf-8")
    _commit(git_repository, "large snapshot")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")
    registry = registry_type(tmp_path / "data")
    registry.build_commit_graph(project["project_id"], sha)

    graph = client.get(f"/api/projects/{project['project_id']}/commits/{sha}/graph",
                       params={"node_limit": 2, "edge_limit": 3})
    history = client.get("/api/projects/history",
                         params={"project_id": project["project_id"], "file_limit": 2})

    assert graph.status_code == history.status_code == 200
    assert len(graph.json()["nodes"]) == 2
    assert len(graph.json()["edges"]) == 3
    assert graph.json()["nodes_has_more"] is True
    assert graph.json()["edges_has_more"] is True
    assert len(history.json()["history"][0]["files_changed"]) == 2
    assert history.json()["files_truncated"] is True


def _commit(repository: Path, message: str) -> None:
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", message, "-q"], check=True, capture_output=True, text=True)


def _git(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True).stdout.strip()
