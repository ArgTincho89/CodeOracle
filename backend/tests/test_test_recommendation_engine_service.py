from __future__ import annotations

from app.services.bug_fix_detector_service import BugFixDetector
from app.services.confidence_scorer_service import ConfidenceScorer
from app.services.test_recommendation_engine_service import TestRecommendationEngine


class _FakeDefectHistory:
    def __init__(self, counts=None):
        self.counts = counts or {}
        self.retro_calls = []

    def get_bug_count(self, project_id, function_name):
        return self.counts.get(function_name, 0)

    def retroactive_learning(self, project_id, changed_functions, is_bug_fix):
        self.retro_calls.append((list(changed_functions), is_bug_fix))


def _engine(defect_history=None):
    return TestRecommendationEngine(
        ConfidenceScorer(),
        BugFixDetector(),
        defect_history or _FakeDefectHistory(),
    )


def _impact(changed=None, impacted=None, contract=None, external=None):
    return {
        "changed_symbols": changed or [],
        "analysis": {
            "impacted_nodes": impacted or [],
            "statistics": {"impacted_symbols_total": len(impacted or [])},
        },
        "contract_analysis": contract or [],
        "external_api_calls": external or [],
    }


def test_direct_change_is_a_direct_recommendation():
    impact = _impact(
        changed=[{"name": "pay", "file_path": "billing.py", "change_type": "compatible"}]
    )
    recs = _engine().generate_recommendations(impact, "b1", {"project_id": "p"})
    assert recs[0]["function_name"] == "pay"
    assert recs[0]["test_type"] == "direct"


def test_transitive_and_regression_types():
    impact = _impact(
        changed=[{"name": "leaf", "file_path": "m.py", "change_type": "breaking"}],
        impacted=[
            {"source_symbol": "function:m.py:leaf", "target_symbol": "function:m.py:mid", "distance": 1, "confidence": 0.85},
        ],
        contract=[{"symbol": "leaf", "file_path": "m.py", "change_kind": "breaking"}],
    )
    recs = _engine().generate_recommendations(impact, "b1", {"project_id": "p"})
    types = {r["function_name"]: r["test_type"] for r in recs}
    assert types["leaf"] == "direct"
    assert types["mid"] == "regression"  # source contract is breaking


def test_historical_bugs_boost_confidence():
    impact = _impact(
        changed=[{"name": "hot", "file_path": "m.py", "change_type": "compatible"}]
    )
    low = _engine(_FakeDefectHistory()).generate_recommendations(
        impact, "b", {"project_id": "p"}
    )[0]["confidence"]
    high = _engine(_FakeDefectHistory({"hot": 3})).generate_recommendations(
        impact, "b", {"project_id": "p"}
    )[0]["confidence"]
    assert high > low


def test_recommendations_sorted_by_confidence_desc():
    impact = _impact(
        changed=[{"name": "a", "file_path": "m.py", "change_type": "breaking"}],
        impacted=[
            {"source_symbol": "function:m.py:a", "target_symbol": "function:m.py:b", "distance": 3, "confidence": 0.6},
            {"source_symbol": "function:m.py:a", "target_symbol": "function:m.py:c", "distance": 1, "confidence": 0.85},
        ],
    )
    recs = _engine().generate_recommendations(impact, "b", {"project_id": "p"})
    confidences = [r["confidence"] for r in recs]
    assert confidences == sorted(confidences, reverse=True)


def test_bug_fix_branch_triggers_retroactive_learning():
    history = _FakeDefectHistory()
    impact = _impact(changed=[{"name": "x", "file_path": "m.py", "change_type": "compatible"}])
    _engine(history).generate_recommendations(
        impact, "b", {"project_id": "p", "commit_message": "fix: crash on checkout"}
    )
    assert history.retro_calls == [(["x"], True)]


def test_non_bugfix_branch_does_not_learn():
    history = _FakeDefectHistory()
    impact = _impact(changed=[{"name": "x", "file_path": "m.py", "change_type": "compatible"}])
    _engine(history).generate_recommendations(
        impact, "b", {"project_id": "p", "commit_message": "feat: new thing"}
    )
    assert history.retro_calls == []
