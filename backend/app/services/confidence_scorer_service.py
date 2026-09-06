"""Multi-factor confidence scoring (QA Oracle Phase 3, Task 3.1).

``final = base × contract_multiplier × defect_boost`` capped at 1.0, rounded to
4 dp.

* contract_multiplier: breaking → 1.0, compatible → 0.9, deprecated → 0.8
* defect_boost: ``1.0 + 0.2 × min(bug_count, 5)`` → 1.0 … 2.0
"""

from __future__ import annotations

_CONTRACT_MULTIPLIER = {"breaking": 1.0, "compatible": 0.9, "deprecated": 0.8}
_DEFAULT_MULTIPLIER = 0.9
_MAX_BUG_COUNT = 5
_ROUND_DIGITS = 4


class ConfidenceScorer:
    @staticmethod
    def score_confidence(
        base_confidence: float, change_kind: str, bug_count: int = 0
    ) -> float:
        multiplier = _CONTRACT_MULTIPLIER.get(
            (change_kind or "").lower(), _DEFAULT_MULTIPLIER
        )
        defect_boost = 1.0 + 0.2 * min(max(bug_count, 0), _MAX_BUG_COUNT)
        final = base_confidence * multiplier * defect_boost
        return round(min(max(final, 0.0), 1.0), _ROUND_DIGITS)


__all__ = ["ConfidenceScorer"]
