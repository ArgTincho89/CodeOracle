"""Language-aware AST symbol extraction for QA Oracle Phase 1.

Uses *tree-sitter* to parse source code and extract top-level callables and
classes.  Every extracted symbol carries a canonical signature in the form::

    {language}:{name}({params}) -> {return_type}

Because a signature encodes the public contract of a symbol, it is later used
by :class:`SymbolChangeDetector` to decide whether a symbol changed structurally
or only in its body.
"""

from __future__ import annotations

import logging
import re
from collections import namedtuple
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from tree_sitter import Parser, Node
from tree_sitter_languages import get_language

from app.parsers.tree_parser import LANGUAGE_BY_EXTENSION

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Domain types
# ---------------------------------------------------------------------------

Symbol = namedtuple(
    "Symbol", ["name", "type", "signature", "line_range", "docstring"]
)

SUPPORTED_LANGUAGES = frozenset({"python", "javascript", "typescript", "java"})

# Fallback regexes for languages without a dedicated tree-sitter grammar.
_FALLBACK_PATTERNS = (
    re.compile(r"^\s*def\s+([A-Za-z_]\w*)\s*\("),
    re.compile(r"^\s*(?:async\s+)?function\s+([A-Za-z_$]\w*)\s*\("),
    re.compile(r"^\s*class\s+([A-Za-z_$]\w*)"),
    re.compile(r"^\s*public\s+(?:static\s+)?[\w<>\[\].]+\s+([A-Za-z_]\w*)\s*\("),
)

_BINARY_SAMPLE_SIZE = 8000


def detect_language(name: str | Path, explicit: str | None = None) -> str | None:
    """Infer the tree-sitter language from ``name`` or return ``explicit``.

    ``explicit`` wins when provided.  Otherwise the file extension is mapped
    through the shared ``LANGUAGE_BY_EXTENSION`` table.
    """
    if explicit:
        return explicit.lower() if explicit.lower() in SUPPORTED_LANGUAGES else None
    suffix = Path(name).suffix.lower()
    return LANGUAGE_BY_EXTENSION.get(suffix)


def _looks_binary(content: str) -> bool:
    """Heuristic: a NUL byte in the first sample usually means binary content."""
    sample = content[:_BINARY_SAMPLE_SIZE]
    return "\x00" in sample


# ---------------------------------------------------------------------------
# Signature builders (one per language family)
# ---------------------------------------------------------------------------

def _compact(text: str) -> str:
    """Collapse internal whitespace, keep leading/trailing trimmed."""
    return re.sub(r"\s+", " ", text).strip()


def _field_text(node: Node, field: str) -> str:
    """Return the decoded text of a child field, or an empty string."""
    child = node.child_by_field_name(field)
    if child is None:
        return ""
    return child.text.decode("utf-8", errors="replace").strip()


def _find_child(node: Node, *types: str) -> Node | None:
    """Return the first direct child of *node* whose type is in *types*."""
    for child in node.children:
        if child.type in types:
            return child
    return None


def _node_grandchildren(node: Node, *container_types: str) -> list[Node]:
    """Return the children of the first *node* child whose type is in *container_types*."""
    container = _find_child(node, *container_types)
    if container is None:
        return []
    return list(container.children)


def _python_parameters(node: Node) -> str:
    """Render the parameter list of a python function as ``a: int, b: str``."""
    parts: list[str] = []
    for child in _node_grandchildren(node, "parameters"):
        text = child.text.decode("utf-8", errors="replace")
        if text in {"(", ")", ","} or not text.strip():
            continue
        parts.append(_compact(text))
    return ", ".join(parts)


def _js_parameters(node: Node) -> str:
    """Render the formal parameter list of a JS/TS function."""
    parts: list[str] = []
    for child in _node_grandchildren(node, "formal_parameters", "parameters"):
        if child.type not in {
            "required_parameter",
            "optional_parameter",
            "identifier",
            "rest_pattern",
        }:
            continue
        name = _first_identifier(child) or ""
        type_text = _node_type_annotation(child)
        if type_text and name:
            parts.append(f"{name}: {_compact(type_text)}")
        elif name:
            parts.append(name)
        else:
            text = child.text.decode("utf-8", errors="replace")
            parts.append(_compact(text))
    return ", ".join(parts)


def _node_type_annotation(node: Node) -> str:
    """Best-effort type annotation text from a JS/TS parameter node."""
    annotation = _find_child(node, "type_annotation", "type")
    if annotation is None:
        return ""
    text = annotation.text.decode("utf-8", errors="replace").replace(":", "", 1).strip()
    return " ".join(text.split())


def _first_identifier(node: Node) -> str:
    for child in node.children:
        if child.type in {"identifier", "property_identifier"}:
            return child.text.decode("utf-8", errors="replace")
    return ""


def _js_return_type(node: Node) -> str:
    for child in node.children:
        if child.type == "type_annotation":
            return child.text.decode("utf-8", errors="replace").replace(":", "", 1).strip()
    return ""


def _java_parameters(node: Node) -> str:
    """Render the formal parameter list of a Java method."""
    parts: list[str] = []
    for child in _node_grandchildren(node, "formal_parameters"):
        text = child.text.decode("utf-8", errors="replace")
        if text in {"(", ")", ","} or not text.strip():
            continue
        parts.append(_compact(text))
    return ", ".join(parts)


def _java_method_signature(node: Node, name: str) -> str:
    """Build a ``public RetType name(params)``-style signature for a Java method."""
    modifiers = node.child_by_field_name("modifiers")
    access = ""
    if modifiers is not None:
        mod_text = modifiers.text.decode("utf-8", errors="replace").strip()
        for keyword in ("public", "protected", "private"):
            if re.search(rf"\b{keyword}\b", mod_text):
                access = keyword
                break
    return_type = _field_text(node, "type")
    if not return_type:
        return_type = _firsttype_child(node)
    params = _java_parameters(node)
    throws = node.child_by_field_name("throws")
    throws_text = ""
    if throws is not None:
        throws_text = throws.text.decode("utf-8", errors="replace").strip()
    head = f"{access} {return_type} {name}({params})" if return_type else f"{name}({params})"
    if throws_text:
        head = f"{head} {_compact(throws_text)}"
    return " ".join(head.split())


def _firsttype_child(node: Node) -> str:
    """Best-effort return-type text for a Java method without a ``type`` field."""
    # A Java method_declaration's first direct child after modifiers is the type.
    for child in node.children:
        if child.type == "modifiers":
            continue
        if child.type in {
            "identifier",
            "formal_parameters",
            "block",
            "{",
            "throws",
            "=",
            ";",
        }:
            continue
        if child.is_named:
            return child.text.decode("utf-8", errors="replace").strip()
    return ""


# ---------------------------------------------------------------------------
# Symbol extractor service
# ---------------------------------------------------------------------------

class SymbolExtractorService:
    """Extract top-level function/class symbols from source code.

    The service is stateless: the same content and language always produce the
    same list of symbols.  It accepts an optional ``TreeSitterParser``-compatible
    object for reuse, but works standalone when none is supplied.
    """

    def __init__(self, parser: "object | None" = None) -> None:
        # Reuse an existing parser if the caller holds one; otherwise manage own.
        self._external_parser = parser
        self._parsers: dict[str, Parser] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def extract_symbols(
        self, file_content: str, language: str | None = None, *, filename: str = ""
    ) -> list[Symbol]:
        """Return the list of ``Symbol`` objects found in *file_content*.

        Parameters
        ----------
        file_content:
            Raw source text to parse.
        language:
            Optional explicit language name (``python``, ``javascript``,
            ``typescript``, ``java``).  When omitted, the language is inferred
            from *filename*; if it still cannot be resolved, the generic
            regex fallback is used.
        filename:
            Optional name used only for language inference.

        Returns
        -------
        list[Symbol]
            Symbols sorted by their start line.  The result is empty when the
            content is binary or cannot be parsed.
        """
        if _looks_binary(file_content):
            logger.warning("Skipping binary-looking content for %s", filename or "?")
            return []

        resolved = language or detect_language(filename or "")
        if resolved is None or resolved not in SUPPORTED_LANGUAGES:
            return self._extract_fallback(file_content)

        try:
            tree = self._parse(resolved, file_content)
        except Exception as exc:  # malformed syntax / parser crash
            logger.warning("Parser failed for %s (%s): %s", filename or resolved, resolved, exc)
            return self._extract_fallback(file_content)

        if tree is None or tree.root_node is None:
            return []

        symbols = self._extract_from_root(tree.root_node, resolved, file_content)
        symbols.sort(key=lambda s: s.line_range[0])
        return symbols

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def _parse(self, language: str, content: str) -> object | None:
        parser = self._external_parser
        if parser is not None:
            parser.set_language(get_language(language))
            return parser.parse(content.encode("utf-8"))
        own = self._get_parser(language)
        return own.parse(content.encode("utf-8"))

    def _get_parser(self, language: str) -> Parser:
        existing = self._parsers.get(language)
        if existing is not None:
            return existing
        parser = Parser()
        parser.set_language(get_language(language))
        self._parsers[language] = parser
        return parser

    # ------------------------------------------------------------------
    # Language-specific extraction
    # ------------------------------------------------------------------

    def _extract_from_root(
        self, root: Node, language: str, content: str
    ) -> list[Symbol]:
        if language == "python":
            return self._extract_python(root, content)
        if language in {"javascript", "typescript"}:
            return self._extract_js_ts(root, language, content)
        if language == "java":
            return self._extract_java(root, content)
        return []

    def _extract_python(self, root: Node, content: str) -> list[Symbol]:
        symbols: list[Symbol] = []
        for node in _top_level(root):
            if node.type == "function_definition":
                symbols.append(self._python_function(node, content, is_method=False))
            elif node.type == "class_definition":
                name = _field_text(node, "name")
                if not name:
                    continue
                sig = f"python:{name}()"
                symbols.append(Symbol(name, "class", sig, _line_range(node), _python_docstring(node, content)))
            elif node.type == "decorated_definition":
                inner = node.child_by_field_name("definition")
                if inner is not None and inner.type == "function_definition":
                    symbols.append(self._python_function(inner, content, is_method=False))
                elif inner is not None and inner.type == "class_definition":
                    name = _field_text(inner, "name")
                    if name:
                        sig = f"python:{name}()"
                        symbols.append(Symbol(name, "class", sig, _line_range(inner), ""))
            elif node.type == "expression_statement":
                symbols.extend(self._python_module_assignment(node, content))
        return symbols

    def _python_function(self, node: Node, content: str, *, is_method: bool) -> Symbol:
        name = _field_text(node, "name")
        if not name:
            # Anonymous assignment of a lambda
            return Symbol(name or "?", "function", "", _line_range(node), "")
        params = _python_parameters(node)
        return_type = _node_type_text(node)
        sig = f"python:{name}({params})"
        if return_type:
            sig = f"{sig} -> {return_type}"
        sym_type = "method" if is_method else "function"
        return Symbol(name, sym_type, sig, _line_range(node), _python_docstring(node, content))

    def _python_module_assignment(self, node: Node, content: str) -> list[Symbol]:
        """Capture module-level assignments (top-level constants)."""
        results: list[Symbol] = []
        assign = next((c for c in node.children if c.type == "assignment"), None)
        if assign is None:
            return results
        target = assign.child_by_field_name("left")
        if target is None:
            return results
        name = target.text.decode("utf-8", errors="replace").strip()
        if not name or "<<anonymous>>" in name:
            return results
        sig = f"python:{name} = <value>"
        results.append(Symbol(name, "assignment", sig, _line_range(node), ""))
        return results

    def _extract_js_ts(self, root: Node, language: str, content: str) -> list[Symbol]:
        symbols: list[Symbol] = []
        for node in _top_level(root):
            symbols.extend(self._js_ts_node(node, language, content, standalone=True))
        return symbols

    def _js_ts_node(self, node: Node, language: str, content: str, *, standalone: bool) -> list[Symbol]:
        if node.type == "function_declaration":
            return [self._js_function(node, language)]
        if node.type == "class_declaration":
            name = _field_text(node, "name") or _first_identifier(node)
            if not name:
                return []
            sig = f"{language}:{name}()"
            return [Symbol(name, "class", sig, _line_range(node), "")]
        if node.type == "interface_declaration" or node.type == "type_alias_declaration":
            target = _field_text(node, "name") or _first_identifier(node)
            if not target:
                return []
            kind = "interface" if node.type == "interface_declaration" else "type_alias"
            sig = f"{language}:{target}()"
            return [Symbol(target, kind, sig, _line_range(node), "")]
        if node.type == "export_statement":
            # Unwrap export default / export function / export class / export const
            inner = node.child_by_field_name("declaration")
            if inner is not None:
                return self._js_ts_node(inner, language, content, standalone=True)
            found: list[Symbol] = []
            for child in node.children:
                if child.type in {
                    "function_declaration",
                    "class_declaration",
                    "lexical_declaration",
                    "variable_declaration",
                    "interface_declaration",
                    "type_alias_declaration",
                }:
                    found.extend(self._js_ts_node(child, language, content, standalone=True))
            return found
        if node.type in {"lexical_declaration", "variable_declaration"}:
            # const name = arrow => {...};  export const name = value
            return self._js_variable(node, language)
        if node.type == "method_definition" :
            return [self._js_method(node, language)]
        return []

    def _js_function(self, node: Node, language: str) -> Symbol:
        name = _field_text(node, "name") or _first_identifier(node) or "?"
        params = _js_parameters(node)
        return_type = _js_return_type(node)
        sig = f"{language}:{name}({params})"
        if return_type:
            sig = f"{sig}: {return_type}"
        return Symbol(name, "function", sig, _line_range(node), "")

    def _js_method(self, node: Node, language: str) -> Symbol:
        name = _field_text(node, "name") or _first_identifier(node) or "?"
        params = _js_parameters(node)
        return_type = _js_return_type(node)
        sig = f"{language}:{name}({params})"
        if return_type:
            sig = f"{sig}: {return_type}"
        return Symbol(name, "method", sig, _line_range(node), "")

    def _js_variable(self, node: Node, language: str) -> list[Symbol]:
        results: list[Symbol] = []
        for declarator in node.children:
            if declarator.type != "variable_declarator":
                continue
            name = (declarator.child_by_field_name("name") or _first_identifier(declarator))
            if isinstance(name, Node):
                name_text = name.text.decode("utf-8", errors="replace")
            else:
                name_text = name
            value = declarator.child_by_field_name("value")
            if value is not None and value.type == "arrow_function":
                params = _js_parameters(value)
                return_type = _js_return_type(value)
                sig = f"{language}:{name_text}({params})"
                if return_type:
                    sig = f"{sig}: {return_type}"
                results.append(Symbol(name_text, "function", sig, _line_range(node), ""))
            else:
                sig = f"{language}:{name_text} = <value>"
                results.append(Symbol(name_text, "assignment", sig, _line_range(node), ""))
        return results

    def _extract_java(self, root: Node, content: str) -> list[Symbol]:
        symbols: list[Symbol] = []
        for node in _top_level(root):
            if node.type == "class_declaration":
                name = _field_text(node, "name") or _first_identifier(node)
                if not name:
                    continue
                sig = f"java:{name}()"
                symbols.append(Symbol(name, "class", sig, _line_range(node), ""))
                for child in node.children:
                    if child.type == "class_body":
                        for member in child.children:
                            if member.type == "method_declaration":
                                symbols.append(self._java_method(member))
            elif node.type == "interface_declaration":
                name = _field_text(node, "name") or _first_identifier(node)
                if not name:
                    continue
                sig = f"java:{name}()"
                symbols.append(Symbol(name, "interface", sig, _line_range(node), ""))
                for child in node.children:
                    if child.type == "interface_body":
                        for member in child.children:
                            if member.type == "method_declaration":
                                symbols.append(self._java_method(member))
        return symbols

    def _java_method(self, node: Node) -> Symbol:
        name = _field_text(node, "name") or _first_identifier(node) or "?"
        sig = f"java:{_java_method_signature(node, name)}"
        return Symbol(name, "method", sig, _line_range(node), "")

    # ------------------------------------------------------------------
    # Generic fallback (regex) for unsupported languages
    # ------------------------------------------------------------------

    def _extract_fallback(self, content: str) -> list[Symbol]:
        symbols: list[Symbol] = []
        for lineno, raw in enumerate(content.splitlines(), start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            for pattern in _FALLBACK_PATTERNS:
                match = pattern.match(stripped)
                if match:
                    name = match.group(1)
                    sig = f"fallback:{name}(...)"
                    symbols.append(Symbol(name, "function", sig, (lineno, lineno), ""))
                    break
        return symbols


# ---------------------------------------------------------------------------
# Module-level helpers shared across language handlers
# ---------------------------------------------------------------------------

def _top_level(node: Node) -> Iterable[Node]:
    """Yield the direct children of *node* (i.e. top-level statements)."""
    return node.children


def _line_range(node: Node):
    return (node.start_point[0] + 1, node.end_point[0] + 1)


def _node_type_text(node: Node) -> str:
    """Extract the ``-> X`` return annotation, if present, for a python function."""
    for child in node.children:
        if child.type == "type":
            return child.text.decode("utf-8", errors="replace").strip()
    return ""


def _python_docstring(node: Node, content: str) -> str:
    """Return the first statement's docstring literal, or an empty string."""
    body = node.child_by_field_name("body")
    if body is None:
        return ""
    for child in body.children:
        if child.type == "expression_statement":
            _expressions = [c for c in child.children if c.type == "string"]
            if _expressions:
                return _expressions[0].text.decode("utf-8", errors="replace").strip()
        if child.type == "block":
            for inner in child.children:
                if inner.type == "expression_statement":
                    _expressions = [c for c in inner.children if c.type == "string"]
                    if _expressions:
                        return _expressions[0].text.decode("utf-8", errors="replace").strip()
                break
    return ""


__all__ = [
    "Symbol",
    "SymbolExtractorService",
    "detect_language",
]
