from __future__ import annotations

import pytest

from app.services.confidence_scorer_service import ConfidenceScorer


@pytest.mark.parametrize(
    "base, kind, bugs, expected",
    [
        (0.85, "breaking", 0, 0.85),
        (0.85, "compatible", 0, 0.765),
        (0.85, "deprecated", 0, 0.68),
        (0.85, "breaking", 3, 1.0),          # 0.85 * 1.0 * 1.6 = 1.36 -> capped
        (0.5, "compatible", 1, 0.54),         # 0.5 * 0.9 * 1.2
        (0.5, "deprecated", 5, 0.8),          # 0.5 * 0.8 * 2.0
        (0.85, "unknown-kind", 0, 0.765),     # defaults to the compatible multiplier
    ],
)
def test_score_confidence_matches_formula(base, kind, bugs, expected):
    assert ConfidenceScorer.score_confidence(base, kind, bugs) == expected


def test_bug_count_is_capped_at_five():
    assert ConfidenceScorer.score_confidence(
        0.1, "compatible", 99
    ) == ConfidenceScorer.score_confidence(0.1, "compatible", 5)


def test_result_never_exceeds_one_or_drops_below_zero():
    assert ConfidenceScorer.score_confidence(2.0, "breaking", 5) == 1.0
    assert ConfidenceScorer.score_confidence(-1.0, "breaking", 0) == 0.0
