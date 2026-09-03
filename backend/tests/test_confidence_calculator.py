"""Unit tests for ConfidenceCalculator."""

from __future__ import annotations

import pytest

from app.services.confidence_calculator_service import ConfidenceCalculator


class TestConfidenceCalculator:
    """Verify the distance-based confidence formula."""

    def test_distance_zero_returns_one(self) -> None:
        assert ConfidenceCalculator.calculate_confidence(0) == 1.0

    def test_distance_one_returns_085(self) -> None:
        assert ConfidenceCalculator.calculate_confidence(1) == 0.85

    def test_distance_two(self) -> None:
        # 0.85 ** 2 = 0.7225
        assert ConfidenceCalculator.calculate_confidence(2) == 0.7225

    def test_distance_five(self) -> None:
        # 0.85 ** 5 ≈ 0.4437 (rounded to 4 dp)
        assert ConfidenceCalculator.calculate_confidence(5) == round(0.85 ** 5, 4)

    def test_distance_ten_returns_small_positive(self) -> None:
        assert ConfidenceCalculator.calculate_confidence(10) == round(0.85 ** 10, 4)

    def test_negative_distance_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            ConfidenceCalculator.calculate_confidence(-1)

    def test_excessive_distance_returns_zero(self) -> None:
        assert ConfidenceCalculator.calculate_confidence(100) == 0.0

    def test_non_int_raises_type_error(self) -> None:
        with pytest.raises(TypeError):
            ConfidenceCalculator.calculate_confidence(1.5)  # type: ignore[arg-type]

    def test_monotonically_decreasing(self) -> None:
        values = [ConfidenceCalculator.calculate_confidence(d) for d in range(6)]
        for i in range(1, len(values)):
            assert values[i] < values[i - 1]

    def test_all_values_within_bounds(self) -> None:
        for d in range(0, 11):
            val = ConfidenceCalculator.calculate_confidence(d)
            assert 0.0 <= val <= 1.0
