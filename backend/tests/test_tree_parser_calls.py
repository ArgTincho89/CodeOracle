from __future__ import annotations

from pathlib import Path

from app.parsers.tree_parser import TreeSitterParser


def _parse(tmp_path: Path, name: str, code: str):
    path = tmp_path / name
    path.write_text(code, encoding="utf-8")
    return TreeSitterParser().parse_file(path)


def test_python_call_chain_is_captured(tmp_path: Path) -> None:
    analysis = _parse(
        tmp_path,
        "m.py",
        "def leaf():\n    return 1\n\n"
        "def middle():\n    return leaf()\n\n"
        "def top():\n    return middle()\n",
    )
    assert ("middle", "leaf") in analysis.calls
    assert ("top", "middle") in analysis.calls


def test_method_call_resolves_to_trailing_identifier(tmp_path: Path) -> None:
    analysis = _parse(
        tmp_path,
        "m.py",
        "import requests\n\ndef fetch():\n    return requests.get('x')\n",
    )
    assert ("fetch", "get") in analysis.calls


def test_module_level_calls_are_not_recorded(tmp_path: Path) -> None:
    analysis = _parse(
        tmp_path,
        "m.py",
        "def helper():\n    return 1\n\nhelper()\n",
    )
    assert analysis.calls == []


def test_nested_functions_attribute_to_the_innermost(tmp_path: Path) -> None:
    analysis = _parse(
        tmp_path,
        "m.py",
        "def outer():\n"
        "    def inner():\n"
        "        return leaf()\n"
        "    return inner()\n\n"
        "def leaf():\n    return 1\n",
    )
    assert ("inner", "leaf") in analysis.calls
    assert ("outer", "inner") in analysis.calls
    assert ("outer", "leaf") not in analysis.calls


def test_javascript_call_chain(tmp_path: Path) -> None:
    analysis = _parse(
        tmp_path,
        "m.js",
        "function leaf() { return 1; }\nfunction middle() { return leaf(); }\n",
    )
    assert ("middle", "leaf") in analysis.calls


def test_java_method_invocation(tmp_path: Path) -> None:
    analysis = _parse(
        tmp_path,
        "M.java",
        "class M {\n"
        "  int leaf() { return 1; }\n"
        "  int middle() { return leaf(); }\n"
        "}\n",
    )
    assert ("middle", "leaf") in analysis.calls
