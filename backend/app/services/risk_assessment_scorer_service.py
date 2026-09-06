"""Roll a list of test recommendations up into a GREEN / YELLOW / RED risk level
(QA Oracle Phase 4, Task 4.2).
"""

from __future__ import annotations

from typing import Any

GREEN = "GREEN"
YELLOW = "YELLOW"
RED = "RED"

_SUMMARY = {
    GREEN: "Low risk — changes are mostly compatible.",
    YELLOW: "Medium risk — some breaking changes; review recommended.",
    RED: "High risk — many high-confidence / breaking changes.",
}


class RiskAssessmentScorer:
    @staticmethod
    def assess_risk(recommendations: list[dict[str, Any]]) -> dict[str, Any]:
        if not recommendations:
            return {
                "risk_level": GREEN,
                "avg_confidence": 0.0,
                "breaking_count": 0,
                "deprecation_count": 0,
                "external_api_count": 0,
                "summary": "No changes — no risk.",
            }

        confidences = [float(r.get("confidence", 0.0)) for r in recommendations]
        avg_confidence = round(sum(confidences) / len(confidences), 4)

        if avg_confidence < 0.4:
            level = GREEN
        elif avg_confidence < 0.6:
            level = YELLOW
        else:
            level = RED

        return {
            "risk_level": level,
            "avg_confidence": avg_confidence,
            "breaking_count": sum(
                1 for r in recommendations if r.get("change_kind") == "breaking"
            ),
            "deprecation_count": sum(
                1 for r in recommendations if r.get("change_kind") == "deprecated"
            ),
            "external_api_count": sum(
                1 for r in recommendations if r.get("test_type") == "external"
            ),
            "summary": _SUMMARY[level],
        }


__all__ = ["RiskAssessmentScorer", "GREEN", "YELLOW", "RED"]
