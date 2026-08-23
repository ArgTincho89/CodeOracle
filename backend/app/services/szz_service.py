from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.defects import DefectCandidateRecord, DefectRecord
from app.models.history import CommitRecord


ALGORITHM_VERSION = "szz-conservative-v1"
SUPPORTED_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".cs", ".go", ".java", ".js", ".jsx", ".kt", ".php", ".py", ".rb", ".rs", ".swift", ".ts", ".tsx"}
HUNK_RE = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class SzzCandidateService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def generate(self, project_id: str, repo_path: str, defect_id: int | None = None) -> dict[str, Any]:
        query = select(DefectRecord).where(DefectRecord.project_id == project_id)
        if defect_id is not None:
            query = query.where(DefectRecord.id == defect_id)
        defects = self.session.scalars(query.order_by(DefectRecord.id)).all()
        if defect_id is not None and not defects:
            raise ValueError(f"Defect not found for project_id={project_id}: {defect_id}")

        result: list[dict[str, Any]] = []
        diagnostics: list[dict[str, Any]] = []
        for defect in defects:
            self.session.execute(delete(DefectCandidateRecord).where(DefectCandidateRecord.defect_id == defect.id))
            candidates, skipped = self._generate_defect(project_id, Path(repo_path).resolve(), defect)
            self.session.add_all(candidates)
            self.session.flush()
            result.extend(self._response(candidate) for candidate in candidates)
            diagnostics.extend({"defect_id": defect.id, **item} for item in skipped)
        self.session.commit()
        return {"project_id": project_id, "candidates": result, "diagnostics": diagnostics}

    def list(self, project_id: str, defect_id: int | None = None) -> list[dict[str, Any]]:
        query = select(DefectCandidateRecord).join(DefectRecord).where(DefectRecord.project_id == project_id)
        if defect_id is not None:
            query = query.where(DefectCandidateRecord.defect_id == defect_id)
        return [self._response(item) for item in self.session.scalars(query.order_by(DefectCandidateRecord.id)).all()]

    def _generate_defect(self, project_id: str, root: Path, defect: DefectRecord) -> tuple[list[DefectCandidateRecord], list[dict[str, Any]]]:
        candidates: list[DefectCandidateRecord] = []
        diagnostics: list[dict[str, Any]] = []
        for fixing in defect.fixing_commits:
            commit = self.session.scalar(select(CommitRecord).where(CommitRecord.project_id == project_id, CommitRecord.sha == fixing.commit_sha))
            parents = commit.parents if commit else []
            if not commit or len(parents) != 1:
                diagnostics.append({"fixing_commit_sha": fixing.commit_sha, "status": "skipped", "reason": "missing_commit_or_non_single_parent"})
                continue
            if commit.summary.strip().lower().startswith("revert "):
                diagnostics.append({"fixing_commit_sha": fixing.commit_sha, "status": "skipped", "reason": "revert_commit"})
                continue
            parent = parents[0].parent_sha
            for changed in commit.changed_files:
                path = changed.new_path or changed.old_path
                if changed.status in {"R", "C"}:
                    diagnostics.append(self._skip(fixing.commit_sha, path, "rename_or_copy"))
                    continue
                if changed.is_binary or not path or not self._supported(path):
                    diagnostics.append(self._skip(fixing.commit_sha, path, "unsupported_or_binary_file"))
                    continue
                ranges = self._deleted_ranges(root, parent, fixing.commit_sha, path)
                if not ranges:
                    diagnostics.append(self._skip(fixing.commit_sha, path, "no_deleted_lines_format_or_add_only"))
                    continue
                blamed: dict[str, list[int]] = {}
                for start, end in ranges:
                    for sha, line in self._blame(root, parent, path, start, end):
                        blamed.setdefault(sha, []).append(line)
                if not blamed:
                    diagnostics.append(self._skip(fixing.commit_sha, path, "blame_unavailable"))
                    continue
                ambiguous = len(blamed) > 1
                for introducing_sha, lines in sorted(blamed.items()):
                    candidates.append(DefectCandidateRecord(
                        defect_id=defect.id, fixing_commit_sha=fixing.commit_sha,
                        introducing_commit_sha=introducing_sha, path=path,
                        line_start=min(lines), line_end=max(lines),
                        confidence=0.5 if ambiguous else 0.85,
                        algorithm_version=ALGORITHM_VERSION,
                        status="ambiguous" if ambiguous else "probable",
                        provenance=json.dumps({"method": "git-blame-parent", "parent_sha": parent, "fix_ranges": ranges, "line_evidence": sorted(lines)}, sort_keys=True),
                    ))
        return candidates, diagnostics

    def _deleted_ranges(self, root: Path, parent: str, fixing: str, path: str) -> list[tuple[int, int]]:
        result = self._git(root, "diff", "--no-ext-diff", "--unified=0", parent, fixing, "--", path)
        ranges: list[tuple[int, int]] = []
        for match in HUNK_RE.finditer(result.stdout):
            start = int(match.group(1))
            count = int(match.group(2) or "1")
            if count:
                ranges.append((start, start + count - 1))
        return ranges

    def _blame(self, root: Path, revision: str, path: str, start: int, end: int) -> list[tuple[str, int]]:
        result = self._git(root, "blame", "--line-porcelain", revision, "-L", f"{start},{end}", "--", path)
        blamed: list[tuple[str, int]] = []
        current_sha: str | None = None
        current_line = start
        for line in result.stdout.splitlines():
            if line and not line.startswith(("\t", " ")) and len(line.split()) >= 3 and re.fullmatch(r"[0-9a-f]{7,40}", line.split()[0]):
                current_sha = line.split()[0]
                current_line = int(line.split()[2])
            elif line.startswith("\t") and current_sha:
                blamed.append((current_sha, current_line))
                current_line += 1
        return blamed

    def _git(self, root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)

    def _supported(self, path: str) -> bool:
        lowered = path.lower()
        return Path(lowered).suffix in SUPPORTED_SUFFIXES and not any(part in {"generated", "vendor", "node_modules"} for part in Path(lowered).parts)

    def _skip(self, fixing: str, path: str | None, reason: str) -> dict[str, Any]:
        return {"fixing_commit_sha": fixing, "path": path, "status": "skipped", "reason": reason}

    def _response(self, candidate: DefectCandidateRecord) -> dict[str, Any]:
        return {"id": candidate.id, "defect_id": candidate.defect_id, "fixing_commit_sha": candidate.fixing_commit_sha, "introducing_commit_sha": candidate.introducing_commit_sha, "path": candidate.path, "line_start": candidate.line_start, "line_end": candidate.line_end, "confidence": candidate.confidence, "algorithm_version": candidate.algorithm_version, "status": candidate.status, "provenance": json.loads(candidate.provenance)}
