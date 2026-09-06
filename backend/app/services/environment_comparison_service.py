"""Compare impact analysis + test recommendations across two environments
(QA Oracle Phase 4, Task 4.1).

Environment names are treated as branch refs (``INT`` / ``PRE`` / ``PRO`` or an
explicit branch). Mapping an env label to a different branch name is a
project-configuration concern and is out of scope here.
"""

from __future__ import annotations

from typing import Any

from app.services.risk_assessment_scorer_service import RiskAssessmentScorer

_CONFIDENCE_EPSILON = 1e-9


class EnvironmentComparisonService:
    def __init__(
        self,
        impact_service: Any,
        rec_engine: Any,
        project_registry: Any = None,
        risk_scorer: Any = None,
    ) -> None:
        self.impact_service = impact_service
        self.rec_engine = rec_engine
        self.project_registry = project_registry
        self.risk_scorer = risk_scorer or RiskAssessmentScorer()

    def compare_environments(
        self,
        project_id: str,
        from_env: str,
        to_env: str,
        baseline: str = "main",
    ) -> dict[str, Any]:
        from_branch = self._resolve_env(from_env)
        to_branch = self._resolve_env(to_env)

        impact_from = self.impact_service.analyze_impact(
            project_id, from_branch, baseline
        )
        impact_to = self.impact_service.analyze_impact(project_id, to_branch, baseline)

        recs_from = self.rec_engine.generate_recommendations(
            impact_from, from_branch, {"project_id": project_id}
        )
        recs_to = self.rec_engine.generate_recommendations(
            impact_to, to_branch, {"project_id": project_id}
        )

        from_by_name = {r["function_name"]: r for r in recs_from}
        to_by_name = {r["function_name"]: r for r in recs_to}

        added = [r for name, r in to_by_name.items() if name not in from_by_name]
        removed = [r for name, r in from_by_name.items() if name not in to_by_name]
        changed = [
            {
                "function_name": name,
                "from_confidence": from_by_name[name]["confidence"],
                "to_confidence": to_by_name[name]["confidence"],
            }
            for name in from_by_name.keys() & to_by_name.keys()
            if abs(
                from_by_name[name]["confidence"] - to_by_name[name]["confidence"]
            )
            > _CONFIDENCE_EPSILON
        ]

        merged = list({**from_by_name, **to_by_name}.values())
        merged.sort(key=lambda r: r["confidence"], reverse=True)
        risk = self.risk_scorer.assess_risk(merged)

        return {
            "from_env_summary": _env_summary(from_env, from_branch, impact_from, recs_from),
            "to_env_summary": _env_summary(to_env, to_branch, impact_to, recs_to),
            "merged_test_plan": merged,
            "delta": {"added": added, "removed": removed, "changed": changed},
            "risk_level": risk["risk_level"],
            "risk": risk,
        }

    def _resolve_env(self, env: str) -> str:
        registry = self.project_registry
        resolver = getattr(registry, "resolve_env_branch", None)
        if callable(resolver):
            try:
                return resolver(env) or env
            except Exception:  # pragma: no cover - fall back to the literal name
                return env
        return env


def _env_summary(
    env: str, branch: str, impact: dict[str, Any], recs: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "env": env,
        "branch": branch,
        "num_changed": len(impact.get("changed_symbols", [])),
        "num_impacted": impact.get("analysis", {})
        .get("statistics", {})
        .get("impacted_symbols_total", 0),
        "num_recommendations": len(recs),
    }


__all__ = ["EnvironmentComparisonService"]
