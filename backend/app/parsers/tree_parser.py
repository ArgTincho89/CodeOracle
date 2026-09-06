from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from tree_sitter import Parser
from tree_sitter_languages import get_language


LANGUAGE_BY_EXTENSION = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
}

LANGUAGE_NAMES = {"python", "javascript", "typescript", "java"}

# Tree-sitter node types used for call-site extraction (Task 1.5a).
_CALL_NODE_TYPES = {
    "python": {"call"},
    "javascript": {"call_expression"},
    "typescript": {"call_expression"},
    "java": {"method_invocation"},
}
_FUNC_DEF_TYPES = {
    "python": {"function_definition"},
    "javascript": {"function_declaration", "method_definition"},
    "typescript": {"function_declaration", "method_definition"},
    "java": {"method_declaration", "constructor_declaration"},
}
_IDENT_TYPES = {"identifier", "field_identifier", "property_identifier", "name"}


@dataclass
class Symbol:
    name: str
    kind: str
    start_line: int
    end_line: int


@dataclass
class FileAnalysis:
    path: str
    language: str
    imports: list[str] = field(default_factory=list)
    classes: list[str] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)
    # (caller_function_name, callee_name) pairs for calls made inside a function
    # body. Module-level calls are not recorded (no function-node caller).
    calls: list[tuple[str, str]] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    size_bytes: int = 0
    lines: int = 0
    complexity: int = 1


class TreeSitterParser:
    """Parse repository files with Tree-sitter and extract structural symbols."""

    def __init__(self) -> None:
        self._parsers: dict[str, Parser] = {}

    def parse_file(self, file_path: str | Path) -> FileAnalysis | None:
        path = Path(file_path)
        language_name = LANGUAGE_BY_EXTENSION.get(path.suffix.lower())
        if language_name is None:
            return None

        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            try:
                source = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                return None
        except OSError:
            return None

        parser = self._get_parser(language_name)
        tree = parser.parse(source.encode("utf-8"))
        root = tree.root_node

        imports = self._extract_imports(root, language_name)
        classes = self._extract_classes(root, language_name)
        functions = self._extract_functions(root, language_name)
        calls = self._extract_calls(root, language_name)
        symbols = [
            Symbol(name=name, kind="class", start_line=start, end_line=end)
            for name, start, end in classes
        ] + [
            Symbol(name=name, kind="function", start_line=start, end_line=end)
            for name, start, end in functions
        ]

        return FileAnalysis(
            path=str(path),
            language=language_name,
            imports=imports,
            classes=[name for name, _, _ in classes],
            functions=[name for name, _, _ in functions],
            calls=calls,
            symbols=symbols,
            size_bytes=len(source.encode("utf-8")),
            lines=source.count("\n") + (1 if source else 0),
            complexity=1 + sum(
                1 for child in self._walk(root)
                if child.type in {"if_statement", "for_statement", "while_statement", "case", "except_clause", "catch_clause", "conditional_expression"}
            ),
        )

    def parse_repository(self, root_path: str | Path) -> list[FileAnalysis]:
        root = Path(root_path)
        if not root.exists():
            return []

        analyses: list[FileAnalysis] = []
        for candidate in sorted(root.rglob("*")):
            if not candidate.is_file():
                continue
            if candidate.suffix.lower() not in LANGUAGE_BY_EXTENSION:
                continue
            analysis = self.parse_file(candidate)
            if analysis is not None:
                analyses.append(analysis)
        return analyses

    def _get_parser(self, language_name: str) -> Parser:
        existing = self._parsers.get(language_name)
        if existing is not None:
            return existing

        parser = Parser()
        parser.set_language(get_language(language_name))
        self._parsers[language_name] = parser
        return parser

    def _extract_imports(self, node, language_name: str) -> list[str]:
        imports: list[str] = []
        for child in self._walk(node):
            kind = child.type
            if language_name == "python":
                if kind in {"import_statement", "import_from_statement"}:
                    imports.append(child.text.decode("utf-8", errors="ignore").strip())
            elif language_name in {"javascript", "typescript"}:
                if kind == "import_statement":
                    imports.append(child.text.decode("utf-8", errors="ignore").strip())
            elif language_name == "java":
                if kind == "import_declaration":
                    imports.append(child.text.decode("utf-8", errors="ignore").strip())
        return imports

    def _extract_classes(self, node, language_name: str) -> list[tuple[str, int, int]]:
        targets = {"class_definition", "class_declaration", "interface_declaration"}
        if language_name == "java":
            targets = {"class_declaration", "interface_declaration", "enum_declaration"}
        return self._extract_named_symbols(node, targets)

    def _extract_functions(self, node, language_name: str) -> list[tuple[str, int, int]]:
        targets = {"function_definition", "async_function_definition"}
        if language_name in {"javascript", "typescript"}:
            targets = {"function_declaration", "method_definition", "arrow_function"}
        if language_name == "java":
            targets = {"method_declaration"}
        return self._extract_named_symbols(node, targets)

    def _extract_named_symbols(
        self, node, target_types: set[str]
    ) -> list[tuple[str, int, int]]:
        results: list[tuple[str, int, int]] = []
        for child in self._walk(node):
            if child.type not in target_types:
                continue
            name = self._extract_node_name(child)
            if not name:
                continue
            results.append((name, child.start_point[0] + 1, child.end_point[0] + 1))
        return results

    def _extract_node_name(self, node) -> str | None:
        for child in node.children:
            if child.type in {"identifier", "type_identifier", "name"}:
                value = child.text.decode("utf-8", errors="ignore").strip()
                if value:
                    return value
        return None

    def _extract_calls(self, node, language_name: str) -> list[tuple[str, str]]:
        """Return (caller_function, callee_name) pairs for in-function calls.

        Best-effort: the callee is the trailing identifier of the call target
        (``obj.method()`` -> ``method``), and a call is attributed to the
        smallest enclosing named function/method.
        """
        func_types = _FUNC_DEF_TYPES.get(language_name, set())
        call_types = _CALL_NODE_TYPES.get(language_name, set())
        if not func_types or not call_types:
            return []

        functions: list[tuple[int, int, str]] = []
        for candidate in self._walk(node):
            if candidate.type in func_types:
                name = self._extract_node_name(candidate)
                if name:
                    functions.append(
                        (candidate.start_byte, candidate.end_byte, name)
                    )
        if not functions:
            return []

        calls: list[tuple[str, str]] = []
        for candidate in self._walk(node):
            if candidate.type not in call_types:
                continue
            callee = self._callee_name(candidate, language_name)
            if not callee:
                continue
            caller = self._innermost_function(candidate, functions)
            if caller is not None:
                calls.append((caller, callee))
        return calls

    @staticmethod
    def _innermost_function(
        node, functions: list[tuple[int, int, str]]
    ) -> str | None:
        start, end = node.start_byte, node.end_byte
        best_name: str | None = None
        best_span: int | None = None
        for f_start, f_end, name in functions:
            if f_start <= start and end <= f_end:
                span = f_end - f_start
                if best_span is None or span < best_span:
                    best_span, best_name = span, name
        return best_name

    def _callee_name(self, call_node, language_name: str) -> str | None:
        if language_name == "java":
            name = call_node.child_by_field_name("name")
            if name is not None:
                return name.text.decode("utf-8", errors="ignore").strip() or None
            return None
        target = call_node.child_by_field_name("function")
        if target is None:
            return None
        return self._trailing_identifier(target)

    @staticmethod
    def _trailing_identifier(node) -> str | None:
        if node.type in _IDENT_TYPES:
            return node.text.decode("utf-8", errors="ignore").strip() or None
        for child in reversed(node.children):
            if child.type in _IDENT_TYPES:
                return child.text.decode("utf-8", errors="ignore").strip() or None
        return None

    def _walk(self, node) -> Iterable:
        yield node
        for child in node.children:
            yield from self._walk(child)
