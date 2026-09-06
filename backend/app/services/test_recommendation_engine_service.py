"""Rank QA test recommendations from a Phase 1+2 impact analysis
(QA Oracle Phase 3, Task 3.4).

Consumes the ``dict`` returned by ``ImpactAnalysisService.analyze_impact`` and
produces a confidence-sorted list of recommendation dicts. Also drives the
learning loop: a bug-fix branch increments the per-function defect history.
"""

from __future__ import annotations

from typing import Any

_EFFORT_MINUTES = {"direct": 120, "transitive": 90, "regression": 180, "external": 60}
_CONTRACT_KINDS = {"breaking", "compatible", "deprecated"}


class TestRecommendationEngine:
    __test__ = False  # not a pytest test class despite the name

    def __init__(
        self,
        confidence_scorer: Any,
        bug_fix_detector: Any,
        defect_history_service: Any,
        impact_analysis_service: Any = None,
    ) -> None:
        self.confidence_scorer = confidence_scorer
        self.bug_fix_detector = bug_fix_detector
        self.defect_history_service = defect_history_service
        self.impact_analysis_service = impact_analysis_service

    def generate_recommendations(
        self,
        impact_analysis: dict[str, Any],
        branch_id: str,
        branch_metadata: dict[str, Any],
    ) -> list[dict[str, Any]]:
        project_id = branch_metadata.get("project_id", "")
        bug_fix = self.bug_fix_detector.detect_bug_fix(
            branch_metadata.get("commit_message", ""),
            branch_metadata.get("is_bug_fix"),
        )

        contract_by_symbol = {
            entry["symbol"]: _normalize_kind(entry.get("change_kind"))
            for entry in impact_analysis.get("contract_analysis", [])
        }
        external_files = {
            entry.get("file_path")
            for entry in impact_analysis.get("external_api_calls", [])
        }

        recommendations: list[dict[str, Any]] = []
        changed_names: list[str] = []

        for changed in impact_analysis.get("changed_symbols", []):
            name, file_path, raw_kind = _changed_fields(changed)
            changed_names.append(name)
            change_kind = contract_by_symbol.get(name, _normalize_kind(raw_kind))
            bug_count = self._bug_count(project_id, name)
            confidence = self.confidence_scorer.score_confidence(
                1.0, change_kind, bug_count
            )
            test_type = "external" if file_path in external_files else "direct"
            recommendations.append(
                self._recommendation(
                    name, file_path, test_type, 0, confidence, change_kind, bug_count
                )
            )

        impacted = impact_analysis.get("analysis", {}).get("impacted_nodes", [])
        for node in impacted:
            target = node.get("target_symbol", "")
            target_name = _short_name(target)
            distance = int(node.get("distance", 1))
            base = float(node.get("confidence", 0.85 ** distance))
            source_kind = contract_by_symbol.get(
                _short_name(node.get("source_symbol", "")), "compatible"
            )
            bug_count = self._bug_count(project_id, target_name)
            confidence = self.confidence_scorer.score_confidence(
                base, source_kind, bug_count
            )
            test_type = "regression" if source_kind == "breaking" else "transitive"
            recommendations.append(
                self._recommendation(
                    target_name,
                    _path_from_id(target),
                    test_type,
                    distance,
                    confidence,
                    source_kind,
                    bug_count,
                )
            )

        recommendations.sort(key=lambda r: r["confidence"], reverse=True)

        if bug_fix["is_bug_fix"] and self.defect_history_service is not None:
            self.defect_history_service.retroactive_learning(
                project_id, changed_names, True
            )

        return recommendations

    # ------------------------------------------------------------------

    def _bug_count(self, project_id: str, function_name: str) -> int:
        if self.defect_history_service is None:
            return 0
        return self.defect_history_service.get_bug_count(project_id, function_name)

    @staticmethod
    def _recommendation(
        name: str,
        file_path: str | None,
        test_type: str,
        distance: int,
        confidence: float,
        change_kind: str,
        bug_count: int,
    ) -> dict[str, Any]:
        return {
            "function_name": name,
            "file_path": file_path,
            "test_type": test_type,
            "distance": distance,
            "confidence": confidence,
            "change_kind": change_kind,
            "bug_count": bug_count,
            "reason": _reason(test_type, name, distance),
            "scenarios": _scenarios(test_type, name),
            "estimated_effort_minutes": _EFFORT_MINUTES[test_type],
            "priority": _priority(confidence),
        }


def _changed_fields(changed: Any) -> tuple[str, str | None, str]:
    if isinstance(changed, dict):
        return (
            changed.get("name", ""),
            changed.get("file_path"),
            changed.get("change_type") or "compatible",
        )
    return _short_name(str(changed)), _path_from_id(str(changed)), "compatible"


def _normalize_kind(kind: Any) -> str:
    value = (kind or "").lower()
    return value if value in _CONTRACT_KINDS else "compatible"


def _short_name(node_id: str) -> str:
    parts = node_id.split(":")
    return parts[-1] if parts else node_id


def _path_from_id(node_id: str) -> str | None:
    parts = node_id.split(":")
    return parts[1] if len(parts) >= 3 else None


def _priority(confidence: float) -> str:
    if confidence >= 0.8:
        return "high"
    if confidence >= 0.5:
        return "medium"
    return "low"


def _reason(test_type: str, name: str, distance: int) -> str:
    return {
        "direct": f"{name} was changed directly",
        "transitive": f"{name} transitively depends on a changed function (distance {distance})",
        "regression": f"{name} is reachable from a breaking change (distance {distance})",
        "external": f"{name} changed and calls an external service",
    }[test_type]


def _scenarios(test_type: str, name: str) -> list[str]:
    return {
        "direct": [f"Test `{name}` directly with the new signature / behaviour"],
        "transitive": [f"Exercise `{name}` and assert it still behaves through the changed callee"],
        "regression": [
            f"Run the regression suite covering `{name}`",
            f"Verify `{name}` against the previous contract",
        ],
        "external": [f"Test `{name}` against the external integration (mock + contract)"],
    }[test_type]


__all__ = ["TestRecommendationEngine"]
