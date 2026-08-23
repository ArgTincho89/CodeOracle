from app.services.predictor import RiskPredictor


def test_predictor_boundaries() -> None:
    predictor = RiskPredictor()

    assert predictor.predict({}) == 13.22
    assert predictor.predict({"files_touched": 999, "churn": 999, "complexity_delta": 999, "historical_defects": 999}) <= 100.0
    assert predictor.classify_cause({"internal_risk": -1, "external_risk": 2}) == {
        "internal": 0.0,
        "external": 1.0,
    }
