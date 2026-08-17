from __future__ import annotations

from pathlib import Path

from app.parsers.tree_parser import TreeSitterParser


class RepositoryIndexer:
    """Repository crawling and file indexing scaffold."""

    def __init__(self) -> None:
        self.parser = TreeSitterParser()

    def scan(self, root_path: str | Path) -> list[str]:
        root = Path(root_path)
        if not root.exists():
            return []
        return [str(path) for path in root.rglob("*") if path.is_file()]

    def index_repository(self, root_path: str | Path) -> dict[str, object]:
        root = Path(root_path)
        if not root.exists():
            return {"repo_path": str(root), "files_scanned": 0, "files_indexed": 0, "summary": {}}

        analyses = self.parser.parse_repository(root)
        summary = {
            "files_indexed": len(analyses),
            "functions": sum(len(file_analysis.functions) for file_analysis in analyses),
            "classes": sum(len(file_analysis.classes) for file_analysis in analyses),
            "imports": sum(len(file_analysis.imports) for file_analysis in analyses),
        }
        return {
            "repo_path": str(root),
            "files_scanned": len(self.scan(root)),
            "files_indexed": len(analyses),
            "summary": summary,
            "files": [
                {
                    "path": analysis.path,
                    "language": analysis.language,
                    "imports": analysis.imports,
                    "classes": analysis.classes,
                    "functions": analysis.functions,
                }
                for analysis in analyses
            ],
        }
