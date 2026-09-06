from __future__ import annotations

from app.services.deprecation_detector_service import DeprecationDetector


def _d() -> DeprecationDetector:
    return DeprecationDetector()


def test_python_deprecated_decorator() -> None:
    code = "@deprecated\ndef old_api():\n    return 1\n"
    result = _d().detect_deprecation(code)
    assert result["is_deprecated"] is True


def test_java_deprecated_annotation() -> None:
    code = "@Deprecated\npublic int legacy() { return 0; }"
    result = _d().detect_deprecation(code)
    assert result["is_deprecated"] is True


def test_comment_based_deprecation_with_replacement() -> None:
    code = "def old():\n    # deprecated: use new_thing instead\n    return 1\n"
    result = _d().detect_deprecation(code)
    assert result["is_deprecated"] is True
    assert result["replacement"] == "new_thing"


def test_todo_remove_comment() -> None:
    code = "def temp():\n    # TODO: remove after Q3\n    return 1\n"
    assert _d().detect_deprecation(code)["is_deprecated"] is True


def test_no_marker() -> None:
    code = "def healthy():\n    return 42\n"
    result = _d().detect_deprecation(code)
    assert result == {"is_deprecated": False, "message": None, "replacement": None}


def test_docstring_jsdoc_deprecated() -> None:
    result = _d().detect_deprecation("function f() {}", docstring="/** @deprecated use g */")
    assert result["is_deprecated"] is True
    assert result["replacement"] == "g"
