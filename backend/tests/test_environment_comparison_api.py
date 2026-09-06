from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.routes import get_service_container
from app.main import app
from app.services.impact_analysis_service import RefNotFoundError


class _FakeEnvService:
    def __init__(self, behavior="ok"):
        self.behavior = behavior

    def compare_environments(self, project_id, from_env, to_env, baseline):
        if self.behavior == "missing":
            raise RefNotFoundError(f"branch ref not found: {to_env}")
        return {
            "from_env_summary": {"env": from_env, "branch": from_env},
            "to_env_summary": {"env": to_env, "branch": to_env},
            "merged_test_plan": [{"function_name": "a", "confidence": 0.7}],
            "delta": {"added": [], "removed": [], "changed": []},
            "risk_level": "YELLOW",
        }


class _Container:
    def __init__(self, behavior="ok"):
        self._svc = _FakeEnvService(behavior)

    def get_service(self, name):
        assert name == "EnvironmentComparisonService"
        return self._svc


@pytest.fixture
def client_for():
    def _make(behavior="ok"):
        app.dependency_overrides[get_service_container] = lambda: _Container(behavior)
        return TestClient(app)

    yield _make
    app.dependency_overrides.pop(get_service_container, None)


def test_comparison_returns_200(client_for):
    resp = client_for("ok").post(
        "/api/v1/projects/p1/environment-comparison",
        json={"from_env": "INT", "to_env": "PRE"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["risk_level"] == "YELLOW"
    assert body["from_env_summary"]["env"] == "INT"


def test_unknown_environment_returns_404(client_for):
    resp = client_for("missing").post(
        "/api/v1/projects/p1/environment-comparison",
        json={"from_env": "INT", "to_env": "GHOST"},
    )
    assert resp.status_code == 404


def test_missing_required_env_is_422(client_for):
    resp = client_for("ok").post(
        "/api/v1/projects/p1/environment-comparison", json={"from_env": "INT"}
    )
    assert resp.status_code == 422
