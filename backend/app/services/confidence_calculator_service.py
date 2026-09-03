"""Stateless confidence scoring for impact-distance decay.

The confidence formula is ``0.85 ** distance``, capped to [0.0, 1.0] and
rounded to four decimal places.  A negative distance is invalid and a
distance greater than 10 returns 0.0 (below meaningful threshold).
"""

from __future__ import annotations

_DECAY_BASE = 0.85
_MAX_DISTANCE = 10
_ROUND_DIGITS = 4


class ConfidenceCalculator:
    """Pure-utility service: confidence from BFS hop distance."""

    @staticmethod
    def calculate_confidence(distance: int) -> float:
        """Return the confidence score for a given BFS hop distance.

        Parameters
        ----------
        distance:
            Non-negative integer hop distance from the changed symbol.

        Returns
        -------
        float
            Confidence value in [0.0, 1.0], rounded to 4 decimal places.

        Raises
        ------
        ValueError
            When *distance* is negative.
        """
        if not isinstance(distance, int):
            raise TypeError(f"distance must be an int, got {type(distance).__name__}")
        if distance < 0:
            raise ValueError("distance must be non-negative")
        if distance > _MAX_DISTANCE:
            return 0.0
        raw = _DECAY_BASE ** distance
        return round(min(raw, 1.0), _ROUND_DIGITS)
