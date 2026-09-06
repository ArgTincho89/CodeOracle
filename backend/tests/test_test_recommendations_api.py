from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.routes import get_service_container
from app.main import app
from app.models.qa_oracle import BranchImpactAnalysis, SymbolChange
from app.services.bug_fix_detector_service import BugFixDetector
from app.services.confidence_scorer_service import ConfidenceScorer
from app.services.defect_history_service import DefectHistoryService
from app.services.markdown_exporter_service import MarkdownExporter
from app.services.test_recommendation_engine_service import TestRecommendationEngine

_IMPACT = {
    "id": "1",
    "status": "completed",
    "analysis": {
        "impacted_nodes": [
            {"source_symbol": "function:m.py:leaf", "target_symbol": "function:m.py:mid", "distance": 1, "confidence": 0.85},
        ],
        "statistics": {"impacted_symbols_total": 1},
        "cached": False,
    },
    "changed_symbols": [
        {"name": "leaf", "file_path": "m.py", "change_type": "breaking",
         "old_signature": "leaf()", "new_signature": "leaf(x)"},
    ],
    "contract_analysis": [{"symbol": "leaf", "file_path": "m.py", "change_kind": "breaking"}],
    "deprecation_info": [],
    "external_api_calls": [],
    "pagination": {"page": 1, "page_size": 100, "total": 1, "total_pages": 1, "has_next": False},
    "polling_url": None,
}


class _FakeGitDiffer:
    def head_commit_message(self, *_a, **_k):
        return "feat: change leaf signature"


class _FakeImpactService:
    git_differ = _FakeGitDiffer()

    def analyze_impact(self, *_a, **_k):
        return _IMPACT


class _Container:
    def __init__(self, session=None):
        self.session = session
        history = _FakeHistory()
        self._services = {
            "ImpactAnalysisService": _FakeImpactService(),
            "TestRecommendationService": TestRecommendationEngine(
                ConfidenceScorer(), BugFixDetector(), history
            ),
            "MarkdownExporterService": MarkdownExporter(),
            "DefectHistoryService": (
                DefectHistoryService(session) if session is not None else history
            ),
        }

    def get_service(self, name):
        return self._services[name]


class _FakeHistory:
    def get_bug_count(self, *_a):
        return 0

    def retroactive_learning(self, *_a, **_k):
        pass


@pytest.fixture
def client():
    app.dependency_overrides[get_service_container] = lambda: _Container()
    yield TestClient(app)
    app.dependency_overrides.pop(get_service_container, None)


def test_test_recommendations_returns_plan(client):
    resp = client.post(
        "/api/v1/projects/p1/branches/feature/test-recommendations",
        json={"confidence_threshold": 0.0},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["test_plan"] and "markdown" in body
    names = {r["function_name"] for r in body["test_plan"]}
    assert {"leaf", "mid"} <= names


def test_high_threshold_filters_recommendations(client):
    high = client.post(
        "/api/v1/projects/p1/branches/feature/test-recommendations",
        json={"confidence_threshold": 0.99},
    ).json()
    low = client.post(
        "/api/v1/projects/p1/branches/feature/test-recommendations",
        json={"confidence_threshold": 0.0},
    ).json()
    assert len(high["test_plan"]) <= len(low["test_plan"])


def test_exclude_regression(client):
    resp = client.post(
        "/api/v1/projects/p1/branches/feature/test-recommendations",
        json={"confidence_threshold": 0.0, "include_regression": False},
    )
    assert all(r["test_type"] != "regression" for r in resp.json()["test_plan"])


def test_markdown_export_is_a_file_download(client):
    resp = client.get("/api/v1/projects/p1/branches/feature/export-markdown")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/markdown")
    assert "attachment; filename=" in resp.headers["content-disposition"]
    assert resp.text.startswith("# QA Test Plan: feature")


def test_mark_bugfix_updates_flag_and_defect_history(sqlite_session_factory):
    with sqlite_session_factory() as session:
        analysis = BranchImpactAnalysis(
            project_id="p1", branch="feature", baseline="main", status="completed"
        )
        session.add(analysis)
        session.flush()
        session.add(
            SymbolChange(
                analysis_id=analysis.id, project_id="p1", branch="feature",
                symbol_name="leaf", file_path="m.py", change_type="modified",
            )
        )
        session.commit()

        container = _Container(session=session)
        app.dependency_overrides[get_service_container] = lambda: container
        try:
            resp = TestClient(app).post(
                "/api/v1/projects/p1/branches/feature/mark-bugfix",
                json={"is_bug_fix": True, "reason": "was actually a regression"},
            )
        finally:
            app.dependency_overrides.pop(get_service_container, None)

        assert resp.status_code == 200
        body = resp.json()
        assert body["is_bug_fix"] is True
        assert body["defect_history_updated"] == ["leaf"]
        assert DefectHistoryService(session).get_bug_count("p1", "leaf") == 1

        refreshed = session.get(BranchImpactAnalysis, analysis.id)
        assert refreshed.is_bug_fix is True
        assert refreshed.is_bug_fix_manual is True


def test_mark_bugfix_404_when_no_analysis(sqlite_session_factory):
    with sqlite_session_factory() as session:
        container = _Container(session=session)
        app.dependency_overrides[get_service_container] = lambda: container
        try:
            resp = TestClient(app).post(
                "/api/v1/projects/nope/branches/none/mark-bugfix",
                json={"is_bug_fix": True},
            )
        finally:
            app.dependency_overrides.pop(get_service_container, None)
    assert resp.status_code == 404
