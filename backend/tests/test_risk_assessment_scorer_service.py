from __future__ import annotations

from app.services.risk_assessment_scorer_service import RiskAssessmentScorer


def _recs(confidences, change_kinds=None, types=None):
    change_kinds = change_kinds or ["compatible"] * len(confidences)
    types = types or ["direct"] * len(confidences)
    return [
        {"confidence": c, "change_kind": k, "test_type": t}
        for c, k, t in zip(confidences, change_kinds, types)
    ]


def test_empty_recommendations_is_green():
    result = RiskAssessmentScorer.assess_risk([])
    assert result["risk_level"] == "GREEN"
    assert result["avg_confidence"] == 0.0


def test_low_confidence_is_green():
    result = RiskAssessmentScorer.assess_risk(_recs([0.2, 0.3, 0.4]))
    assert result["risk_level"] == "GREEN"


def test_medium_confidence_is_yellow():
    result = RiskAssessmentScorer.assess_risk(_recs([0.5, 0.45, 0.55]))
    assert result["risk_level"] == "YELLOW"


def test_high_confidence_breaking_is_red_with_counts():
    result = RiskAssessmentScorer.assess_risk(
        _recs(
            [0.9, 0.8, 0.7],
            change_kinds=["breaking", "breaking", "deprecated"],
            types=["direct", "external", "direct"],
        )
    )
    assert result["risk_level"] == "RED"
    assert result["breaking_count"] == 2
    assert result["deprecation_count"] == 1
    assert result["external_api_count"] == 1
