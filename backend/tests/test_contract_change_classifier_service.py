from __future__ import annotations

from app.services.contract_change_classifier_service import (
    BREAKING,
    COMPATIBLE,
    DEPRECATED,
    ContractChangeClassifier,
)


def _c() -> ContractChangeClassifier:
    return ContractChangeClassifier()


def test_breaking_required_param_added() -> None:
    result = _c().classify_change("do_thing(a)", "do_thing(a, b)")
    assert result["change_kind"] == BREAKING
    assert result["details"]["params_required_added"] == ["b"]


def test_breaking_param_type_changed() -> None:
    result = _c().classify_change("f(a: int)", "f(a: str)")
    assert result["change_kind"] == BREAKING
    assert result["details"]["param_types_changed"] == ["a"]


def test_breaking_return_type_changed() -> None:
    result = _c().classify_change("f() -> int", "f() -> str")
    assert result["change_kind"] == BREAKING
    assert result["details"]["return_type_changed"] is True


def test_compatible_implementation_only() -> None:
    result = _c().classify_change("f(a: int) -> bool", "f(a: int) -> bool")
    assert result["change_kind"] == COMPATIBLE


def test_deprecated_marker_in_context() -> None:
    result = _c().classify_change(
        "f(a)", "f(a, b)", code_context="# deprecated: use g() instead\ndef f(a, b): ..."
    )
    assert result["change_kind"] == DEPRECATED


def test_compatible_optional_param_added() -> None:
    result = _c().classify_change("f(a)", "f(a, b=None)")
    assert result["change_kind"] == COMPATIBLE
    assert result["details"]["params_added"] == ["b"]


def test_malformed_signature_defaults_to_compatible() -> None:
    result = _c().classify_change("not a signature", "still not")
    assert result["change_kind"] == COMPATIBLE


def test_java_style_param_removed_is_breaking() -> None:
    result = _c().classify_change(
        "public int total(int a, String b)", "public int total(int a)"
    )
    assert result["change_kind"] == BREAKING
    assert result["details"]["params_removed"] == ["b"]
