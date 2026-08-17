from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


EXTERNAL_LIBRARY_HINTS = {
    "requests",
    "urllib3",
    "httpx",
    "axios",
    "react",
    "vite",
    "fastapi",
    "flask",
    "django",
    "pandas",
    "numpy",
    "scikit-learn",
    "xgboost",
    "sqlalchemy",
    "tree_sitter",
    "stripe",
    "boto3",
    "google",
    "openai",
}


@dataclass
class ExternalDependency:
    name: str
    kind: str
    file_path: str
    evidence: str
    line: int = 1


class ExternalDependencyDetector:
    """Find third-party packages, HTTP API calls, and external service touchpoints."""

    def detect(self, repo_path: str | Path) -> list[ExternalDependency]:
        root = Path(repo_path)
        if not root.exists():
            return []

        found: list[ExternalDependency] = []
        for file_path in sorted(root.rglob("*")):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in {".py", ".js", ".ts", ".tsx", ".java"}:
                continue
            try:
                text = file_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for line_number, line in enumerate(text.splitlines(), start=1):
                dep = self._match_dependency(file_path, line, line_number)
                if dep is not None:
                    found.append(dep)
        return found

    def _match_dependency(self, file_path: Path, line: str, line_number: int) -> ExternalDependency | None:
        normalized = line.strip()
        if not normalized:
            return None

        for token in EXTERNAL_LIBRARY_HINTS:
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", normalized, flags=re.IGNORECASE):
                return ExternalDependency(
                    name=token,
                    kind="library",
                    file_path=str(file_path),
                    evidence=normalized,
                    line=line_number,
                )

        api_patterns = [
            r"https?://[A-Za-z0-9._/:\-]+",
            r"fetch\s*\(\s*['\"]https?://",
            r"axios\.(get|post|put|delete|patch)\s*\(",
            r"requests\.(get|post|put|delete|patch)\s*\(",
            r"httpx\.(get|post|put|delete|patch)\s*\(",
        ]
        for pattern in api_patterns:
            if re.search(pattern, normalized, flags=re.IGNORECASE):
                api_name = self._extract_api_name(normalized)
                return ExternalDependency(
                    name=api_name or "http_api",
                    kind="api",
                    file_path=str(file_path),
                    evidence=normalized,
                    line=line_number,
                )
        return None

    def _extract_api_name(self, value: str) -> str:
        match = re.search(r"https?://([A-Za-z0-9.-]+)", value)
        if match:
            return match.group(1)
        return value[:80].strip()
