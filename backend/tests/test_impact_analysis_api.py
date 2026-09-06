from __future__ import annotations

from collections import namedtuple

import pytest
from fastapi.testclient import TestClient

from app.api.routes import get_service_container
from app.main import app
from app.services.impact_analysis_service import ImpactAnalysisError, RefNotFoundError

_JobStatus = namedtuple("JobStatus", ["id", "status", "result", "error_msg"])

_OK_RESULT = {
    "id": "1",
    "status": "completed",
    "analysis": {"impacted_nodes": [], "statistics": {"impacted_symbols_total": 0}, "cached": False},
    "changed_symbols": [],
    "pagination": {"page": 1, "page_size": 100, "total": 0, "total_pages": 0, "has_next": False},
    "polling_url": None,
}
_ASYNC_RESULT = {
    "id": "42",
    "status": "pending",
    "analysis": None,
    "changed_symbols": [],
    "pagination": None,
    "polling_url": "/api/v1/analyses/42/status",
}


class _FakeImpactService:
    def __init__(self, behavior="ok"):
        self.behavior = behavior

    def analyze_impact(self, *_args, **_kwargs):
        if self.behavior == "ok":
            return _OK_RESULT
        if self.behavior == "async":
            return _ASYNC_RESULT
        if self.behavior == "ref":
            raise RefNotFoundError("branch ref not found: nope")
        raise ImpactAnalysisError("git backend unavailable")


class _FakeQueue:
    def get_job_status(self, job_id):
        if job_id == "42":
            return _JobStatus("42", "completed", {"impacted_nodes": []}, None)
        return _JobStatus(job_id, "unknown", None, None)


class _FakeContainer:
    def __init__(self, service):
        self._services = {"ImpactAnalysisService": service, "AsyncJobQueue": _FakeQueue()}

    def get_service(self, name):
        return self._services[name]


@pytest.fixture
def client_for():
    created = []

    def _make(behavior="ok"):
        container = _FakeContainer(_FakeImpactService(behavior))
        app.dependency_overrides[get_service_container] = lambda: container
        created.append(True)
        return TestClient(app)

    yield _make
    app.dependency_overrides.pop(get_service_container, None)


def test_normal_request_returns_200(client_for):
    resp = client_for("ok").post(
        "/api/v1/projects/p1/impact-analysis", json={"branch": "feature"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "completed"
    assert "pagination" in body and "analysis" in body


def test_large_branch_returns_202_with_polling_url(client_for):
    resp = client_for("async").post(
        "/api/v1/projects/p1/impact-analysis", json={"branch": "huge"}
    )
    assert resp.status_code == 202
    assert resp.json()["polling_url"] == "/api/v1/analyses/42/status"


def test_unknown_branch_returns_404(client_for):
    resp = client_for("ref").post(
        "/api/v1/projects/p1/impact-analysis", json={"branch": "nope"}
    )
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


def test_git_backend_failure_returns_500(client_for):
    resp = client_for("boom").post(
        "/api/v1/projects/p1/impact-analysis", json={"branch": "feature"}
    )
    assert resp.status_code == 500


def test_invalid_depth_returns_422(client_for):
    resp = client_for("ok").post(
        "/api/v1/projects/p1/impact-analysis", json={"branch": "feature", "depth": 99}
    )
    assert resp.status_code == 422


def test_polling_endpoint_returns_status(client_for):
    client = client_for("async")
    ok = client.get("/api/v1/analyses/42/status")
    assert ok.status_code == 200
    assert ok.json()["status"] == "completed"

    missing = client.get("/api/v1/analyses/999/status")
    assert missing.status_code == 404
