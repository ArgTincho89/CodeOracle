from __future__ import annotations

from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from app.main import app
from app.services import project_registry as project_registry_module
from app.api import routes


def test_health() -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "CodeOracle"}


def test_project_registration_and_validation(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    non_repository = tmp_path / "not-a-repository"
    non_repository.mkdir()

    saved = client.post("/api/projects", json={"name": "Sample", "repo_path": str(git_repository)})
    missing = client.post("/api/projects", json={"repo_path": str(tmp_path / "missing")})
    invalid = client.post("/api/projects", json={"repo_path": str(non_repository)})

    assert saved.status_code == 200
    project_id = saved.json()["project"]["project_id"]
    assert saved.json()["project"]["name"] == "Sample"
    assert Path(saved.json()["project"]["repo_path"]).resolve() == git_repository.resolve()
    assert missing.status_code == 400
    assert "does not exist" in missing.json()["detail"]
    assert invalid.status_code == 400
    assert "not a Git repository" in invalid.json()["detail"]

    history = client.get(f"/api/projects/history?project_id={project_id}")
    assert history.status_code == 200
    assert history.json()["project_id"] == project_id
    assert "history" in history.json()


def test_sync_start_and_status_endpoints(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(git_repository), "add", "module.py"], check=True)
    subprocess.run(
        ["git", "-C", str(git_repository), "commit", "-m", "initial"],
        check=True,
        capture_output=True,
        text=True,
    )
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]

    started = client.post(
        f"/api/projects/history/sync?project_id={project['project_id']}&batch_size=1"
    )
    status = client.get(
        f"/api/projects/history/sync/status?project_id={project['project_id']}"
    )

    assert started.status_code == 200
    assert started.json()["state"] == "completed"
    assert status.status_code == 200
    assert status.json()["processed_commits"] == 1


def test_commit_analysis_endpoints(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def stable():\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(git_repository), "add", "module.py"], check=True)
    subprocess.run(["git", "-C", str(git_repository), "commit", "-m", "analysis"], check=True, capture_output=True, text=True)
    commit_sha = subprocess.run(
        ["git", "-C", str(git_repository), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")

    analyzed = client.post(f"/api/projects/{project['project_id']}/commits/{commit_sha}/analysis")
    retrieved = client.get(f"/api/projects/{project['project_id']}/commits/{commit_sha}/analysis")

    assert analyzed.status_code == 200
    assert analyzed.json()["status"] == "complete"
    assert retrieved.status_code == 200
    assert retrieved.json() == analyzed.json()


def test_commit_graph_endpoints_are_scoped_to_persisted_commit(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def stable():\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(git_repository), "add", "module.py"], check=True)
    subprocess.run(["git", "-C", str(git_repository), "commit", "-m", "graph"], check=True, capture_output=True, text=True)
    commit_sha = subprocess.run(
        ["git", "-C", str(git_repository), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")

    built = client.post(f"/api/projects/{project['project_id']}/commits/{commit_sha}/graph")
    retrieved = client.get(f"/api/projects/{project['project_id']}/commits/{commit_sha}/graph")

    assert built.status_code == 200
    assert built.json()["commit_sha"] == commit_sha
    assert built.json()["completeness"] == "complete"
    assert retrieved.json() == built.json()
