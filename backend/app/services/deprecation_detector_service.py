"""Detect deprecation markers in a function's code / docstring
(QA Oracle Phase 2, Task 2.2).

Recognises Python (`@deprecated`, `DeprecationWarning`, `# deprecated`,
`# TODO: remove`), Java (`@Deprecated`) and JS/TS (`@deprecated` JSDoc,
`// deprecated`). Returns ``is_deprecated=False`` on any parsing problem.
"""

from __future__ import annotations

import re
from typing import Any

_MARKER_PATTERNS = (
    re.compile(r"@deprecated\b", re.IGNORECASE),
    re.compile(r"@deprecation\b", re.IGNORECASE),
    re.compile(r"#\s*deprecated\b", re.IGNORECASE),
    re.compile(r"//\s*deprecated\b", re.IGNORECASE),
    re.compile(r"#\s*TODO:?\s*remove\b", re.IGNORECASE),
    re.compile(r"\bDeprecationWarning\b"),
)

_REPLACEMENT_RE = re.compile(
    r"(?:use|replaced\s+by|replacement:?|instead\s+use|see)\s+[`'\"]?"
    r"([A-Za-z_][\w.]*)",
    re.IGNORECASE,
)

_STRIP_PREFIX_RE = re.compile(r"^[\s#/*>@-]*(?:deprecated|deprecation)[:\s-]*", re.IGNORECASE)


class DeprecationDetector:
    def detect_deprecation(
        self, function_code: str, docstring: str = ""
    ) -> dict[str, Any]:
        blob = f"{function_code or ''}\n{docstring or ''}"
        try:
            match = next(
                (m for m in (p.search(blob) for p in _MARKER_PATTERNS) if m), None
            )
        except Exception:  # pragma: no cover - defensive
            return {"is_deprecated": False, "message": None, "replacement": None}

        if match is None:
            return {"is_deprecated": False, "message": None, "replacement": None}

        replacement_match = _REPLACEMENT_RE.search(blob)
        return {
            "is_deprecated": True,
            "message": _extract_message(blob, match.start()),
            "replacement": replacement_match.group(1) if replacement_match else None,
        }


def _extract_message(blob: str, marker_index: int) -> str | None:
    line_start = blob.rfind("\n", 0, marker_index) + 1
    line_end = blob.find("\n", marker_index)
    line = blob[line_start : line_end if line_end != -1 else None]
    cleaned = _STRIP_PREFIX_RE.sub("", line).strip(" \t#/*->\"'")
    return cleaned or None


__all__ = ["DeprecationDetector"]
