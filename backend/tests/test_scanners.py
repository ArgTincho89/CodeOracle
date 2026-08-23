from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

from app.models.history import CommitRecord
from app.services.profile_service import DEFAULT_PROFILE, configuration_hash
from app.services.scanner_service import AdapterResult, NormalizedFinding, ScannerService
from fastapi.testclient import TestClient
from app.main import app
from app.api import routes
from app.services import project_registry as project_registry_module


def _commit(repository: Path, filename: str, content: str) -> str:
    (repository / filename).write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(repository), "add", filename], check=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", "fixture"], check=True, capture_output=True)
    return subprocess.run(["git", "-C", str(repository), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def _persist_commit(factory, project_id: str, sha: str) -> None:
    with factory() as session:
        session.add(CommitRecord(project_id=project_id, sha=sha, author="test", authored_at=datetime.now(timezone.utc), summary="fixture"))
        session.commit()


class FakeAdapter:
    name = "fake"
    version = "9"

    def __init__(self, result: AdapterResult | None = None, error: Exception | None = None):
        self.result = result
        self.error = error

    def scan(self, root: Path, configuration: dict[str, object]) -> AdapterResult:
        if self.error:
            raise self.error
        return self.result or AdapterResult()


def test_builtin_adapter_normalizes_findings_without_checkout_mutation(git_repository, sqlite_session_factory):
    sha = _commit(git_repository, "module.py", "import requests\n")
    before = subprocess.run(["git", "-C", str(git_repository), "status", "--porcelain"], check=True, capture_output=True, text=True).stdout
    _persist_commit(sqlite_session_factory, "project-a", sha)

    with sqlite_session_factory() as session:
        result = ScannerService(session).run("project-a", git_repository, sha, "dependency-manifest", {}, {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)})

    assert result["status"] == "completed"
    assert result["findings"][0]["category"] == "external-dependency"
    assert result["findings"][0]["location"] == "module.py:1"
    after = subprocess.run(["git", "-C", str(git_repository), "status", "--porcelain"], check=True, capture_output=True, text=True).stdout
    assert after == before


def test_scanner_is_idempotent_on_complete_scope(sqlite_session_factory, git_repository):
    sha = _commit(git_repository, "module.py", "value = 1\n")
    _persist_commit(sqlite_session_factory, "project-a", sha)
    profile = {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
    with sqlite_session_factory() as session:
        service = ScannerService(session)
        first = service.run("project-a", git_repository, sha, "dependency-manifest", {}, profile)
        second = service.run("project-a", git_repository, sha, "dependency-manifest", {}, profile)
    assert second["id"] == first["id"]


def test_scanner_reports_unsupported_tool_and_isolates_projects(sqlite_session_factory, git_repository):
    sha = _commit(git_repository, "module.py", "value = 1\n")
    _persist_commit(sqlite_session_factory, "project-a", sha)
    profile = {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
    with sqlite_session_factory() as session:
        service = ScannerService(session)
        unsupported = service.run("project-a", git_repository, sha, "missing", {}, profile)
        assert unsupported["status"] == "unsupported"
        assert service.list("project-b") == []
        try:
            service.get("project-b", unsupported["id"])
        except ValueError:
            pass
        else:
            raise AssertionError("scanner run escaped project scope")


def test_scanner_persists_timeout_and_failure(sqlite_session_factory, git_repository):
    sha = _commit(git_repository, "module.py", "value = 1\n")
    _persist_commit(sqlite_session_factory, "project-a", sha)
    profile = {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
    with sqlite_session_factory() as session:
        timeout = ScannerService(session, {"timeout": FakeAdapter(error=subprocess.TimeoutExpired(["fake"], 1))}).run("project-a", git_repository, sha, "timeout", {}, profile)
        failure = ScannerService(session, {"failure": FakeAdapter(error=RuntimeError("adapter failed"))}).run("project-a", git_repository, sha, "failure", {}, profile)
    assert timeout["status"] == "timeout"
    assert failure["status"] == "failed"


def test_scanner_normalizes_severity_and_bounds_evidence(sqlite_session_factory, git_repository):
    sha = _commit(git_repository, "module.py", "value = 1\n")
    _persist_commit(sqlite_session_factory, "project-a", sha)
    adapter = FakeAdapter(AdapterResult(findings=[NormalizedFinding("unknown", "category", "module.py:1", "message", "x" * 10000)]))
    profile = {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
    with sqlite_session_factory() as session:
        result = ScannerService(session, {"fake": adapter}).run("project-a", git_repository, sha, "fake", {}, profile)
    assert result["findings"][0]["severity"] == "info"
    assert len(result["findings"][0]["evidence"]) == 8192


def test_scanner_api_run_list_and_get(monkeypatch, tmp_path, git_repository):
    sha = _commit(git_repository, "module.py", "import requests\n")
    registry_type = project_registry_module.ProjectRegistry
    monkeypatch.setattr(routes, "ProjectRegistry", lambda: registry_type(tmp_path / "data"))
    client = TestClient(app)
    project = client.post("/api/projects", json={"repo_path": str(git_repository)}).json()["project"]
    client.post(f"/api/projects/history/ingest?project_id={project['project_id']}")

    response = client.post(f"/api/projects/{project['project_id']}/commits/{sha}/scanner-runs")
    run_id = response.json()["id"]
    assert response.status_code == 200
    assert client.get(f"/api/projects/{project['project_id']}/scanner-runs").json()["runs"]
    assert client.get(f"/api/projects/{project['project_id']}/scanner-runs/{run_id}").json()["id"] == run_id
