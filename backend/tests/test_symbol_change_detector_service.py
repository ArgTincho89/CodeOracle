"""Unit tests for SymbolChangeDetector (Task 1.3) + cross-test with Task 1.2."""

from __future__ import annotations

import pytest

from app.services.symbol_change_detector_service import (
    CHANGE_ADDED,
    CHANGE_MODIFIED,
    CHANGE_REMOVED,
    SymbolChange,
    SymbolChangeDetector,
)
from app.services.symbol_extractor_service import Symbol, SymbolExtractorService

detector = SymbolChangeDetector(SymbolExtractorService())


def _symbol(name: str, signature: str, sym_type: str = "function") -> Symbol:
    return Symbol(
        name=name,
        type=sym_type,
        signature=signature,
        line_range=(1, 1),
        docstring="",
    )


class TestSymbolChangeDetector:
    def test_added_function(self) -> None:
        old_symbols = [_symbol("existing", "python:existing()")]
        new_symbols = [
            _symbol("existing", "python:existing()"),
            _symbol("brand_new", "python:brand_new()"),
        ]
        changes = detector.detect_changes(old_symbols, new_symbols)
        assert len(changes) == 1
        added = changes[0]
        assert added.name == "brand_new"
        assert added.type == CHANGE_ADDED
        assert added.old_signature is None

    def test_removed_function(self) -> None:
        old_symbols = [
            _symbol("keep_me", "python:keep_me()"),
            _symbol("gone", "python:gone()"),
        ]
        new_symbols = [_symbol("keep_me", "python:keep_me()")]
        changes = detector.detect_changes(old_symbols, new_symbols)
        assert len(changes) == 1
        removed = changes[0]
        assert removed.name == "gone"
        assert removed.type == CHANGE_REMOVED
        assert removed.new_signature is None

    def test_signature_changed(self) -> None:
        old_symbols = [_symbol("process", "python:process(a: int)")]
        new_symbols = [_symbol("process", "python:process(a: int, b: str)")]
        changes = detector.detect_changes(old_symbols, new_symbols)
        assert len(changes) == 1
        modified = changes[0]
        assert modified.type == CHANGE_MODIFIED
        assert modified.signature_changed is True
        assert "b: str" in modified.new_signature

    def test_implementation_only_change_not_flagged(self) -> None:
        old_symbols = [
            Symbol(
                name="calculate",
                type="function",
                signature="python:calculate(items: list) -> float",
                line_range=(1, 1),
                docstring="",
            )
        ]
        new_symbols = [
            Symbol(
                name="calculate",
                type="function",
                signature="python:calculate(items: list) -> float",
                line_range=(1, 1),
                docstring="",
            )
        ]
        changes = detector.detect_changes(old_symbols, new_symbols)
        assert changes == []

    def test_no_changes_returns_empty(self) -> None:
        symbols = [_symbol("a", "python:a()"), _symbol("b", "python:b()")]
        assert detector.detect_changes(symbols, symbols) == []


class TestSymbolChangeDetectorIntegration:
    """Cross-test: extractor output fed to the change detector."""

    def test_extractor_to_detector_added_modified(self) -> None:
        old_content = (
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n"
        )
        new_content = (
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n"
            "\n"
            "def sub(a: int, b: int) -> int:\n"
            "    return a - b\n"
        )
        extractor = SymbolExtractorService()
        old_symbols = extractor.extract_symbols(old_content, "python")
        new_symbols = extractor.extract_symbols(new_content, "python")
        changes = detector.detect_changes(old_symbols, new_symbols)
        added = [c for c in changes if c.type == CHANGE_ADDED]
        assert len(added) == 1
        assert added[0].name == "sub"

    def test_extractor_to_detector_signature_change(self) -> None:
        old_content = (
            "def rename(old_param: int) -> str:\n"
            "    return ''\n"
        )
        new_content = (
            "def rename(new_param: str) -> str:\n"
            "    return ''\n"
        )
        extractor = SymbolExtractorService()
        changes = detector.detect_changes(
            extractor.extract_symbols(old_content, "python"),
            extractor.extract_symbols(new_content, "python"),
        )
        assert len(changes) == 1
        assert changes[0].type == CHANGE_MODIFIED
        # Parameter type changed => signature differs.
        assert changes[0].signature_changed is True

    def test_deterministic_ordering(self) -> None:
        symbols_before = [
            _symbol("zebra", "python:zebra()"),
            _symbol("apple", "python:apple()"),
            _symbol("mango", "python:mango()"),
        ]
        symbols_after = [_symbol("apple", "python:apple()")]  # zebra & mango removed
        changes = detector.detect_changes(symbols_before, symbols_after)
        assert len(changes) == 2
        names = [c.name for c in changes]
        assert names == sorted(names)  # mango, then zebra
