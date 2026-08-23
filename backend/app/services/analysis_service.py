from __future__ import annotations

import hashlib
import json
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.analysis import AnalysisArtifact, AnalysisFileRecord
from app.models.history import CommitRecord
from app.parsers.tree_parser import LANGUAGE_BY_EXTENSION, TreeSitterParser
from app.services.profile_service import DEFAULT_PROFILE, configuration_hash
from app.services.scanner_service import safe_extract_tar

ANALYZER_VERSION = "tree-sitter-v1"


class AnalysisService:
    def __init__(self, session: Session, parser: TreeSitterParser | None = None) -> None:
        self.session = session
        self.parser = parser or TreeSitterParser()

    def analyze(self, project_id: str, repo_path: str, commit_sha: str, configuration: dict[str, Any] | None = None,
                profile: dict[str, Any] | None = None) -> dict[str, Any]:
        configuration = configuration or {}
        profile = profile or {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
        profile_name = profile.get("name", "DEFAULT")
        profile_hash = profile.get("configuration_hash", configuration_hash(DEFAULT_PROFILE))
        configuration_json = json.dumps(configuration, sort_keys=True, separators=(",", ":"))
        configuration_digest = hashlib.sha256(configuration_json.encode("utf-8")).hexdigest()
        commit = self.session.scalar(select(CommitRecord).where(CommitRecord.project_id == project_id, CommitRecord.sha == commit_sha))
        if commit is None:
            raise ValueError(f"Commit is not persisted for project_id={project_id}: {commit_sha}")
        artifact = self.session.scalars(select(AnalysisArtifact).where(
            AnalysisArtifact.project_id == project_id, AnalysisArtifact.commit_sha == commit_sha,
            AnalysisArtifact.analyzer_version == ANALYZER_VERSION, AnalysisArtifact.configuration_hash == configuration_digest,
            AnalysisArtifact.profile_name == profile_name, AnalysisArtifact.profile_configuration_hash == profile_hash,
        )).first()
        if artifact is not None and artifact.status in {"complete", "partial"}:
            return self._response(artifact)
        now = datetime.now(timezone.utc)
        if artifact is None:
            artifact = AnalysisArtifact(project_id=project_id, commit_sha=commit_sha, analyzer_version=ANALYZER_VERSION,
                configuration_hash=configuration_digest, configuration=configuration_json, status="running",
                profile_id=profile.get("id"), profile_name=profile["name"],
                profile_configuration_hash=profile_hash, profile_configuration_version=profile.get("configuration_version", 1),
                completeness="none", created_at=now, updated_at=now)
            self.session.add(artifact)
            self.session.flush()
        try:
            with tempfile.TemporaryDirectory(prefix="codeoracle-analysis-") as temporary:
                archive_path = Path(temporary) / "snapshot.tar"
                root = Path(temporary) / "snapshot"
                root.mkdir()
                self._git(Path(repo_path), "archive", "--format=tar", "--output", str(archive_path), commit_sha)
                with tarfile.open(archive_path) as archive:
                    safe_extract_tar(archive, root)
                paths = sorted(path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in LANGUAGE_BY_EXTENSION)
                for path in paths:
                    relative_path = path.relative_to(root).as_posix()
                    try:
                        parsed = self.parser.parse_file(path)
                        if parsed is None:
                            raise ValueError("File could not be parsed")
                        metrics = {"language": parsed.language, "size_bytes": parsed.size_bytes, "lines": parsed.lines,
                            "complexity": parsed.complexity, "imports": parsed.imports, "classes": parsed.classes,
                            "functions": parsed.functions, "symbols": [{"name": s.name, "kind": s.kind,
                            "start_line": s.start_line, "end_line": s.end_line} for s in parsed.symbols]}
                        artifact.files.append(AnalysisFileRecord(path=relative_path, status="parsed", metrics=json.dumps(metrics, sort_keys=True)))
                    except Exception as exc:
                        artifact.files.append(AnalysisFileRecord(path=relative_path, status="failed", error=str(exc)))
            failed = sum(file.status == "failed" for file in artifact.files)
            artifact.status = "partial" if failed else "complete"
            artifact.completeness = "partial" if failed else "complete"
            artifact.updated_at = datetime.now(timezone.utc)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return self._response(artifact)

    def retrieve(self, project_id: str, commit_sha: str, configuration: dict[str, Any] | None = None,
                 profile: dict[str, Any] | None = None, file_limit: int = 200, file_offset: int = 0) -> dict[str, Any]:
        configuration = configuration or {}
        configuration_json = json.dumps(configuration, sort_keys=True, separators=(",", ":"))
        configuration_digest = hashlib.sha256(configuration_json.encode("utf-8")).hexdigest()
        profile = profile or {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
        artifact = self.session.scalars(select(AnalysisArtifact).where(
            AnalysisArtifact.project_id == project_id, AnalysisArtifact.commit_sha == commit_sha,
            AnalysisArtifact.analyzer_version == ANALYZER_VERSION, AnalysisArtifact.configuration_hash == configuration_digest,
            AnalysisArtifact.profile_name == profile.get("name", "DEFAULT"),
            AnalysisArtifact.profile_configuration_hash == profile.get("configuration_hash", configuration_hash(DEFAULT_PROFILE)),
        )).first()
        if artifact is None:
            raise ValueError(f"No analysis artifact found for project_id={project_id}, commit_sha={commit_sha}")
        return self._response(artifact, file_limit, file_offset)

    def _response(self, artifact: AnalysisArtifact, file_limit: int = 200, file_offset: int = 0) -> dict[str, Any]:
        total_files = self.session.query(AnalysisFileRecord).filter_by(artifact_id=artifact.id).count()
        files = []
        for record in self.session.query(AnalysisFileRecord).filter_by(artifact_id=artifact.id).order_by(AnalysisFileRecord.path).offset(file_offset).limit(file_limit).all():
            item: dict[str, Any] = {"path": record.path, "status": record.status}
            if record.error is not None:
                item["error"] = record.error
            if record.metrics is not None:
                item["metrics"] = json.loads(record.metrics)
            files.append(item)
        return {"project_id": artifact.project_id, "commit_sha": artifact.commit_sha,
            "analyzer_version": artifact.analyzer_version, "configuration": json.loads(artifact.configuration),
            "profile_name": artifact.profile_name, "profile_configuration_hash": artifact.profile_configuration_hash,
            "profile_configuration_version": artifact.profile_configuration_version,
            "status": artifact.status, "completeness": artifact.completeness, "files": files,
            "files_total": total_files, "files_limit": file_limit, "files_offset": file_offset,
            "files_has_more": file_offset + len(files) < total_files,
            "files_next_offset": file_offset + len(files) if file_offset + len(files) < total_files else None}

    def _git(self, root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
