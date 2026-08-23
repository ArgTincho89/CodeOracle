from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.services import project_registry as project_registry_module


def test_defect_crud_validates_commit_linkage_and_isolates_projects(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def stable():\n    return 1\n", encoding="utf-8")
    _commit(git_repository, "fix")
    sha = _git(git_repository, "rev-parse", "HEAD")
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
    first = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    second = client.post("/api/projects", json={"repo_path": str(other)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={first['project_id']}")
    client.post(f"/api/projects/history/ingest?project_id={second['project_id']}")

    created = client.post(f"/api/projects/{first['project_id']}/defects", json={
        "title": "Incorrect result", "severity": "high", "categories": ["logic"],
        "environments": ["DEV", "INT"], "root_cause": "Missing guard", "confidence": 0.9,
        "labels": ["confirmed", {"name": "regression", "source": "manual", "confirmed": True}],
        "fixing_commits": [sha], "affected_paths": ["module.py"],
        "affected_symbols": [{"path": "module.py", "symbol": "stable", "line": 1}],
        "provenance": {"recorded_by": "test"},
    })
    assert created.status_code == 201
    defect = created.json()
    assert defect["project_id"] == first["project_id"]
    assert defect["fixing_commits"] == [sha]
    assert defect["labels"][0]["confirmed"] is True

    wrong_project_commit = client.post(f"/api/projects/{first['project_id']}/defects", json={"title": "bad", "fixing_commits": [other_sha]})
    assert wrong_project_commit.status_code == 400
    corrected = client.patch(f"/api/projects/{first['project_id']}/defects/{defect['id']}", json={"severity": "critical", "root_cause": "Corrected cause"})
    assert corrected.status_code == 200
    assert corrected.json()["severity"] == "critical"
    assert corrected.json()["root_cause"] == "Corrected cause"
    assert client.get(f"/api/projects/{second['project_id']}/defects/{defect['id']}").status_code == 404
    assert client.get(f"/api/projects/{first['project_id']}/defects").json()["defects"][0]["id"] == defect["id"]


def test_generate_defect_candidates_endpoint_returns_persisted_candidate_id(monkeypatch, tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")
    _commit(git_repository, "introduce value")
    source.write_text("value = 2\n", encoding="utf-8")
    _commit(git_repository, "change value")
    source.write_text("value = 3\n", encoding="utf-8")
    _commit(git_repository, "fix known bug")
    fixing_sha = _git(git_repository, "rev-parse", "HEAD")

    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")
    defect = client.post(
        f"/api/projects/{project['project_id']}/defects",
        json={"title": "Wrong value", "fixing_commits": [fixing_sha]},
    ).json()

    response = client.post(f"/api/projects/{project['project_id']}/defects/{defect['id']}/candidates")

    assert response.status_code == 200
    candidates = response.json()["candidates"]
    assert len(candidates) == 1
    assert isinstance(candidates[0]["id"], int)
    assert candidates[0]["id"] > 0


def _commit(repository: Path, message: str) -> None:
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", message, "-q"], check=True, capture_output=True, text=True)


def _git(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True).stdout.strip()
