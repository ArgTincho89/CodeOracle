"""Detect bug-fix branches from commit messages, with manual override
(QA Oracle Phase 3, Task 3.2).
"""

from __future__ import annotations

import re
from typing import Any

_KEYWORDS = ("bugfix", "hotfix", "bug", "fix", "patch", "repair")
_KEYWORD_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in _KEYWORDS) + r")\b", re.IGNORECASE
)


class BugFixDetector:
    @staticmethod
    def detect_bug_fix(
        commit_message: str, manual_override: bool | None = None
    ) -> dict[str, Any]:
        if manual_override is not None:
            return {
                "is_bug_fix": bool(manual_override),
                "detected_by": "manual",
                "keywords_found": [],
            }

        if not commit_message:
            return {"is_bug_fix": False, "detected_by": "auto", "keywords_found": []}

        found: list[str] = []
        for match in _KEYWORD_RE.finditer(commit_message):
            keyword = match.group(1).lower()
            if keyword not in found:
                found.append(keyword)

        return {
            "is_bug_fix": bool(found),
            "detected_by": "auto",
            "keywords_found": found,
        }


__all__ = ["BugFixDetector"]
