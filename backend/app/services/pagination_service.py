"""Deterministic in-memory pagination for QA Oracle result sets.

An impact analysis can produce thousands of ``ImpactNode`` / test-recommendation
rows. ``PaginationEngine.paginate`` slices an already-materialized list and
returns the requested page plus the metadata the API layer needs. The
``PaginationInfo`` fields mirror the ``PaginationSchema`` response model
one-for-one, so ``PaginationSchema(**info._asdict())`` is a valid mapping.
"""

from __future__ import annotations

import logging
from collections import namedtuple
from math import ceil
from typing import Any, Sequence

logger = logging.getLogger(__name__)

MIN_PAGE_SIZE = 10
MAX_PAGE_SIZE = 500
DEFAULT_PAGE_SIZE = 100

PaginationInfo = namedtuple(
    "PaginationInfo",
    ["page", "page_size", "total", "total_pages", "has_next"],
)


class PaginationEngine:
    """Stateless slicing of a materialized result list into pages."""

    @staticmethod
    def paginate(
        items: Sequence[Any],
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> tuple[list[Any], PaginationInfo]:
        """Return ``(page_items, info)`` for *items* at *page* / *page_size*.

        ``page`` must be ``>= 1`` (raises ``ValueError`` otherwise). ``page_size``
        outside ``[MIN_PAGE_SIZE, MAX_PAGE_SIZE]`` is clamped into range with a
        logged warning. A ``page`` past the last page yields an empty list (not
        an error) with ``has_next=False``.
        """
        if page < 1:
            raise ValueError(f"page must be >= 1, got {page}")

        effective_page_size = PaginationEngine._clamp_page_size(page_size)

        total = len(items)
        total_pages = ceil(total / effective_page_size) if total else 0
        start = (page - 1) * effective_page_size
        end = start + effective_page_size
        page_items = list(items[start:end])
        has_next = page < total_pages

        info = PaginationInfo(
            page=page,
            page_size=effective_page_size,
            total=total,
            total_pages=total_pages,
            has_next=has_next,
        )
        return page_items, info

    @staticmethod
    def _clamp_page_size(page_size: int) -> int:
        if page_size < MIN_PAGE_SIZE:
            logger.warning(
                "page_size %s below minimum %s; clamping", page_size, MIN_PAGE_SIZE
            )
            return MIN_PAGE_SIZE
        if page_size > MAX_PAGE_SIZE:
            logger.warning(
                "page_size %s above maximum %s; clamping", page_size, MAX_PAGE_SIZE
            )
            return MAX_PAGE_SIZE
        return page_size


__all__ = [
    "PaginationEngine",
    "PaginationInfo",
    "MIN_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "DEFAULT_PAGE_SIZE",
]
