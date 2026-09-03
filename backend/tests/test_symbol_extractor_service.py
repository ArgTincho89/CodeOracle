"""Unit tests for SymbolExtractorService (Task 1.2)."""

from __future__ import annotations

import pytest

from app.services.symbol_extractor_service import (
    Symbol,
    SymbolExtractorService,
    detect_language,
)

extractor = SymbolExtractorService()


def _signatures(content: str, language: str) -> list[str]:
    return [s.signature for s in extractor.extract_symbols(content, language)]


def _names(content: str, language: str) -> list[str]:
    return [s.name for s in extractor.extract_symbols(content, language)]


class TestLanguageDetection:
    def test_detects_python_extension(self) -> None:
        assert detect_language("module.py") == "python"

    def test_detects_typescript_extension(self) -> None:
        assert detect_language("component.tsx") == "typescript"

    def test_java_extension(self) -> None:
        assert detect_language("Main.java") == "java"

    def test_explicit_language_wins(self) -> None:
        assert detect_language("x.txt", explicit="python") == "python"

    def test_unsupported_extension_returns_none(self) -> None:
        assert detect_language("notes.md") is None


class TestPythonExtraction:
    """Three focused Python cases: hints, classes+methods, decorated functions."""

    def test_simple_function_with_type_hints(self) -> None:
        content = (
            "def add(a: int, b: float) -> str:\n"
            "    return str(a + b)\n"
        )
        symbols = extractor.extract_symbols(content, "python")
        assert len(symbols) == 1
        assert symbols[0].name == "add"
        assert symbols[0].type == "function"
        assert symbols[0].signature == "python:add(a: int, b: float) -> str"
        assert symbols[0].line_range == (1, 2)

    def test_class_with_init_and_methods(self) -> None:
        content = (
            "class Counter:\n"
            "    def __init__(self, start: int = 0):\n"
            "        self.value = start\n"
            "    def increment(self) -> int:\n"
            "        self.value += 1\n"
            "        return self.value\n"
        )
        symbols = extractor.extract_symbols(content, "python")
        names = _names(content, "python")
        assert "Counter" in names
        counter = next(s for s in symbols if s.name == "Counter")
        assert counter.type == "class"
        assert counter.signature == "python:Counter()"

    def test_decorated_function(self) -> None:
        content = (
            "@staticmethod\n"
            "def parse(value: str) -> dict:\n"
            "    return {}\n"
        )
        symbols = extractor.extract_symbols(content, "python")
        assert len(symbols) == 1
        assert symbols[0].name == "parse"
        assert "python:parse(value: str) -> dict" in symbols[0].signature


class TestJavaScriptExtraction:
    """Three focused JavaScript cases: functions, class, exports."""

    def test_function_and_arrow(self) -> None:
        content = (
            "function add(a, b) { return a + b; }\n"
            "const double = (x) => x * 2;\n"
        )
        names = _names(content, "javascript")
        assert "add" in names
        assert "double" in names
        add_sig = [s for s in extractor.extract_symbols(content, "javascript") if s.name == "add"][0]
        assert add_sig.signature == "javascript:add(a, b)"

    def test_class_with_constructor_and_methods(self) -> None:
        content = (
            "class Car {\n"
            "  constructor(model) { this.model = model; }\n"
            "  start() { return true; }\n"
            "}\n"
        )
        symbols = extractor.extract_symbols(content, "javascript")
        assert len(symbols) == 1
        assert symbols[0].name == "Car"
        assert symbols[0].type == "class"

    def test_export_default_and_named(self) -> None:
        content = (
            "export default class Widget {\n"
            "  constructor() {}\n"
            "}\n"
            "export const VERSION = 5;\n"
        )
        symbols = extractor.extract_symbols(content, "javascript")
        names = [s.name for s in symbols]
        assert "Widget" in names
        assert "VERSION" in names


class TestTypeScriptExtraction:
    """Three focused TypeScript cases: typed async, generic class, interface."""

    def test_typed_async_function(self) -> None:
        content = (
            "export async function fetchUser(id: number): Promise<User> {\n"
            "  return { id };\n"
            "}\n"
        )
        symbols = extractor.extract_symbols(content, "typescript")
        assert len(symbols) == 1
        assert symbols[0].name == "fetchUser"
        assert symbols[0].signature.startswith("typescript:fetchUser(id: number)")

    def test_class_with_generic_types(self) -> None:
        content = (
            "class Box<T> {\n"
            "  get(value: T): T { return value; }\n"
            "}\n"
        )
        symbols = extractor.extract_symbols(content, "typescript")
        names = [s.name for s in symbols]
        assert "Box" in names
        box = next(s for s in symbols if s.name == "Box")
        assert box.type == "class"
        assert box.signature == "typescript:Box()"

    def test_interface_and_type_alias(self) -> None:
        content = (
            "interface User { id: number }\n"
            "type ID = string;\n"
        )
        symbols = extractor.extract_symbols(content, "typescript")
        types = {s.type for s in symbols}
        assert "interface" in types
        assert "type_alias" in types


class TestJavaExtraction:
    """Focused Java cases: public class/methods, interface."""

    def test_public_class_with_methods(self) -> None:
        content = (
            "public class Greeter {\n"
            "  public String greet(String name) { return name; }\n"
            "}\n"
        )
        symbols = extractor.extract_symbols(content, "java")
        names = [s.name for s in symbols]
        assert "Greeter" in names
        greeter = next(s for s in symbols if s.name == "Greeter")
        assert greeter.type == "class"

    def test_interface_declaration(self) -> None:
        content = "interface Runnable { void run(); }\n"
        symbols = extractor.extract_symbols(content, "java")
        assert any(s.type == "interface" for s in symbols)
        assert "Runnable" in _names(content, "java")

    def test_private_method_and_inner_class(self) -> None:
        content = (
            "public class Outer {\n"
            "  private void hook() {}\n"
            "  public int compute() { return 1; }\n"
            "}\n"
        )
        symbols = extractor.extract_symbols(content, "java")
        method_names = [s.name for s in symbols if s.type == "method"]
        assert "hook" in method_names
        assert "compute" in method_names


class TestRobustness:
    """Graceful handling of malformed, binary, unsupported content."""

    def test_malformed_syntax_does_not_crash(self) -> None:
        content = "def broken(:\n  return\n"
        # Fallback extraction returns something (regex) rather than raising.
        assert extractor.extract_symbols(content, "python") is not None

    def test_binary_content_returns_empty(self) -> None:
        content = "PNG\x00\x00\x12\x00\x00binarygarbage"
        assert extractor.extract_symbols(content, "python") == []

    def test_unsupported_language_uses_fallback(self) -> None:
        content = "function legacy() { return 1; }\nclass Old {}\n"
        symbols = extractor.extract_symbols(content, "ruby")
        names = [s.name for s in symbols]
        assert "legacy" in names
        assert "Old" in names

    def test_empty_content_returns_empty(self) -> None:
        assert extractor.extract_symbols("", "python") == []

    def test_module_level_assignment_captured(self) -> None:
        content = "CONFIG = {'env': 'prod'}\n"
        names = _names(content, "python")
        assert "CONFIG" in names

    def test_docstring_extracted(self) -> None:
        content = (
            'def documented() -> None:\n'
            '    """Summary line."""\n'
            "    pass\n"
        )
        symbols = extractor.extract_symbols(content, "python")
        assert len(symbols) == 1
        assert symbols[0].docstring
        assert "Summary" in symbols[0].docstring
