from __future__ import annotations


FEATURE_KEYS = {
    "files_touched",
    "churn",
    "complexity_delta",
    "historical_defects",
    "author_experience",
    "external_proximity",
    "dependency_version_change",
    "api_contract_modified",
    "contract_tests_failed",
    "risk_signal",
    "internal_risk",
    "external_risk",
}


class RiskPredictor:
    """Simple risk model tuned to the CodeOracle requirements: internal vs external defect risk."""

    def predict(self, features: dict[str, float | int]) -> float:
        files_touched = self._num(features.get("files_touched", 0))
        churn = self._num(features.get("churn", 0))
        complexity_delta = self._num(features.get("complexity_delta", 0))
        historical_defects = self._num(features.get("historical_defects", 0))
        author_experience = self._num(features.get("author_experience", 0.5))
        external_proximity = self._num(features.get("external_proximity", 0))
        dependency_version_change = self._num(features.get("dependency_version_change", 0))
        api_contract_modified = self._num(features.get("api_contract_modified", 0))
        contract_tests_failed = self._num(features.get("contract_tests_failed", 0))
        risk_signal = self._num(features.get("risk_signal", 0.0))

        internal_score = (
            min(files_touched, 20) * 2.5
            + min(churn, 200) * 0.18
            + min(complexity_delta, 100) * 0.3
            + min(historical_defects, 20) * 4.0
            + (1.0 - min(max(author_experience, 0.0), 1.0)) * 18.0
        )

        external_score = (
            external_proximity * 55.0
            + dependency_version_change * 22.0
            + api_contract_modified * 20.0
            + contract_tests_failed * 18.0
            + risk_signal * 25.0
        )

        blended = min(100.0, (internal_score * 0.58) + (external_score * 0.42) + 8.0)
        return round(blended, 2)

    def classify_cause(self, features: dict[str, float | int]) -> dict[str, float]:
        internal = self._safe_probability(features.get("internal_risk", 0.35))
        external = self._safe_probability(features.get("external_risk", 0.45))
        if not any(key in features for key in ["internal_risk", "external_risk"]):
            risk_score = self.predict(features)
            internal = self._safe_probability((100.0 - risk_score) / 100.0)
            external = self._safe_probability(min(1.0, max(0.0, (risk_score / 100.0) * 0.9 + features.get("external_proximity", 0) * 0.6)))
        return {"internal": round(internal, 3), "external": round(external, 3)}

    def estimate(self, features: dict[str, float | int]) -> dict[str, float | int | str]:
        risk_score = self.predict(features)
        cause = self.classify_cause(features)
        summary = (
            "High external dependency risk"
            if cause["external"] >= 0.6
            else "High internal change risk"
            if cause["internal"] >= 0.6
            else "Mixed risk profile"
        )
        return {
            "risk_score": round(risk_score, 2),
            "internal_risk": round(cause["internal"], 3),
            "external_risk": round(cause["external"], 3),
            "summary": summary,
        }

    def _num(self, value: float | int | None) -> float:
        try:
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    def _safe_probability(self, value: float | int | None) -> float:
        prob = self._num(value)
        return max(0.0, min(1.0, prob))
