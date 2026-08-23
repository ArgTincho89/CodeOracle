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

    def _walk(self, node) -> Iterable:
        yield node
        for child in node.children:
            yield from self._walk(child)
