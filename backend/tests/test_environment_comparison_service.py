from __future__ import annotations

from app.services.environment_comparison_service import EnvironmentComparisonService
from app.services.risk_assessment_scorer_service import RiskAssessmentScorer


class _FakeImpact:
    def __init__(self, per_branch):
        self.per_branch = per_branch

    def analyze_impact(self, project_id, branch, baseline):
        return self.per_branch[branch]


class _FakeEngine:
    def __init__(self, per_branch):
        self.per_branch = per_branch

    def generate_recommendations(self, impact, branch_id, metadata):
        return self.per_branch[branch_id]


def _impact(changed=1, impacted=0):
    return {
        "changed_symbols": [{"name": f"c{i}"} for i in range(changed)],
        "analysis": {"impacted_nodes": [], "statistics": {"impacted_symbols_total": impacted}},
        "contract_analysis": [],
        "external_api_calls": [],
    }


def test_delta_added_removed_and_changed():
    impact = _FakeImpact({"INT": _impact(), "PRE": _impact()})
    engine = _FakeEngine(
        {
            "INT": [
                {"function_name": "a", "confidence": 0.5, "test_type": "direct", "change_kind": "compatible"},
                {"function_name": "b", "confidence": 0.6, "test_type": "direct", "change_kind": "compatible"},
            ],
            "PRE": [
                {"function_name": "a", "confidence": 0.9, "test_type": "direct", "change_kind": "breaking"},
                {"function_name": "c", "confidence": 0.8, "test_type": "direct", "change_kind": "breaking"},
            ],
        }
    )
    svc = EnvironmentComparisonService(impact, engine, None, RiskAssessmentScorer())

    result = svc.compare_environments("p1", "INT", "PRE")

    assert {r["function_name"] for r in result["delta"]["added"]} == {"c"}
    assert {r["function_name"] for r in result["delta"]["removed"]} == {"b"}
    assert result["delta"]["changed"][0]["function_name"] == "a"
    assert result["delta"]["changed"][0]["from_confidence"] == 0.5
    assert result["delta"]["changed"][0]["to_confidence"] == 0.9
    assert result["risk_level"] in {"GREEN", "YELLOW", "RED"}
    assert result["from_env_summary"]["env"] == "INT"


def test_identical_environments_have_no_delta():
    recs = [{"function_name": "a", "confidence": 0.5, "test_type": "direct", "change_kind": "compatible"}]
    impact = _FakeImpact({"PRE": _impact(), "PRO": _impact()})
    engine = _FakeEngine({"PRE": recs, "PRO": list(recs)})
    svc = EnvironmentComparisonService(impact, engine, None, RiskAssessmentScorer())

    result = svc.compare_environments("p1", "PRE", "PRO")

    assert result["delta"] == {"added": [], "removed": [], "changed": []}
    assert len(result["merged_test_plan"]) == 1
