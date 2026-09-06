from __future__ import annotations

import time

import pytest

from app.schemas import PaginationSchema
from app.services.pagination_service import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    MIN_PAGE_SIZE,
    PaginationEngine,
    PaginationInfo,
)


class TestPaginationMath:
    def test_first_page_exact_fit_has_no_next(self) -> None:
        items = list(range(100))
        page_items, info = PaginationEngine.paginate(items, page=1, page_size=100)
        assert page_items == list(range(0, 100))
        assert info == PaginationInfo(
            page=1, page_size=100, total=100, total_pages=1, has_next=False
        )

    def test_middle_page_has_next(self) -> None:
        items = list(range(500))
        page_items, info = PaginationEngine.paginate(items, page=2, page_size=100)
        assert page_items == list(range(100, 200))
        assert info.total_pages == 5
        assert info.has_next is True

    def test_last_page_has_no_next(self) -> None:
        items = list(range(5000))
        page_items, info = PaginationEngine.paginate(items, page=50, page_size=100)
        assert page_items == list(range(4900, 5000))
        assert info.has_next is False

    def test_every_page_concatenates_back_to_the_original(self) -> None:
        items = list(range(5000))
        rebuilt: list[int] = []
        for page in range(1, 51):
            page_items, _ = PaginationEngine.paginate(items, page=page, page_size=100)
            rebuilt.extend(page_items)
        assert rebuilt == items

    def test_page_past_the_end_returns_empty_without_error(self) -> None:
        items = list(range(500))
        page_items, info = PaginationEngine.paginate(items, page=99, page_size=100)
        assert page_items == []
        assert info.has_next is False

    def test_empty_items(self) -> None:
        page_items, info = PaginationEngine.paginate([], page=1, page_size=100)
        assert page_items == []
        assert info == PaginationInfo(
            page=1, page_size=100, total=0, total_pages=0, has_next=False
        )

    def test_defaults(self) -> None:
        items = list(range(250))
        page_items, info = PaginationEngine.paginate(items)
        assert info.page == 1
        assert info.page_size == DEFAULT_PAGE_SIZE
        assert len(page_items) == DEFAULT_PAGE_SIZE


class TestValidationAndClamping:
    def test_page_below_one_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            PaginationEngine.paginate([1, 2, 3], page=0)

    def test_page_size_below_minimum_is_clamped(self, caplog: pytest.LogCaptureFixture) -> None:
        items = list(range(100))
        with caplog.at_level("WARNING"):
            page_items, info = PaginationEngine.paginate(items, page=1, page_size=3)
        assert info.page_size == MIN_PAGE_SIZE
        assert len(page_items) == MIN_PAGE_SIZE
        assert "clamping" in caplog.text

    def test_page_size_above_maximum_is_clamped(self, caplog: pytest.LogCaptureFixture) -> None:
        items = list(range(1000))
        with caplog.at_level("WARNING"):
            _, info = PaginationEngine.paginate(items, page=1, page_size=10_000)
        assert info.page_size == MAX_PAGE_SIZE
        assert "clamping" in caplog.text

    def test_page_size_within_range_is_not_clamped(self, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level("WARNING"):
            _, info = PaginationEngine.paginate(list(range(50)), page=1, page_size=25)
        assert info.page_size == 25
        assert caplog.text == ""


class TestScaleAndInterop:
    def test_handles_100k_items_quickly(self) -> None:
        items = list(range(100_000))
        start = time.perf_counter()
        page_items, info = PaginationEngine.paginate(items, page=500, page_size=200)
        elapsed = time.perf_counter() - start
        assert elapsed < 0.5
        assert page_items == list(range(99_800, 100_000))
        assert info.total == 100_000
        assert info.has_next is False

    def test_info_maps_onto_pagination_schema(self) -> None:
        _, info = PaginationEngine.paginate(list(range(300)), page=2, page_size=100)
        schema = PaginationSchema(**info._asdict())
        assert schema.model_dump() == info._asdict()
