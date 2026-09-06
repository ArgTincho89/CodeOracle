from __future__ import annotations

import dataclasses

import pytest
from fastapi.testclient import TestClient

import app.config as config_module
from app.api.routes import get_service_container
from app.main import app


class _Container:
    def get_service(self, name):  # pragma: no cover - not reached when flag is off
        raise AssertionError("service should not be resolved when the feature is off")


@pytest.fixture
def client():
    app.dependency_overrides[get_service_container] = lambda: _Container()
    yield TestClient(app)
    app.dependency_overrides.pop(get_service_container, None)


@pytest.fixture
def disable_flag(monkeypatch):
    def _disable(**overrides):
        monkeypatch.setattr(
            config_module,
            "settings",
            dataclasses.replace(config_module.settings, **overrides),
        )

    return _disable


def test_impact_analysis_404_when_flag_off(client, disable_flag):
    disable_flag(feature_qa_oracle_impact_analysis=False)
    resp = client.post("/api/v1/projects/p/impact-analysis", json={"branch": "b"})
    assert resp.status_code == 404
    assert resp.json()["detail"] == "feature disabled"


def test_test_recommendations_404_when_flag_off(client, disable_flag):
    disable_flag(feature_qa_oracle_test_recommendations=False)
    resp = client.post(
        "/api/v1/projects/p/branches/b/test-recommendations", json={}
    )
    assert resp.status_code == 404


def test_env_comparison_404_when_flag_off(client, disable_flag):
    disable_flag(feature_qa_oracle_env_comparison=False)
    resp = client.post(
        "/api/v1/projects/p/environment-comparison",
        json={"from_env": "INT", "to_env": "PRE"},
    )
    assert resp.status_code == 404


def test_flag_parsing_from_env(monkeypatch):
    monkeypatch.setenv("FEATURE_QA_ORACLE_IMPACT_ANALYSIS", "false")
    monkeypatch.setenv("FEATURE_QA_ORACLE_ENV_COMPARISON", "0")
    settings = config_module.Settings.from_env()
    assert settings.feature_qa_oracle_impact_analysis is False
    assert settings.feature_qa_oracle_env_comparison is False
    assert settings.feature_qa_oracle_test_recommendations is True
