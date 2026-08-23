from __future__ import annotations

import json
import re
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.history import CommitRecord
from app.models.scanner import ScannerFinding, ScannerRun
from app.services.external_dependency_detector import ExternalDependencyDetector
from app.services.profile_service import configuration_hash, validate_safe_metadata

MAX_OUTPUT = 8192
SCANNER_VERSION = "1"


@dataclass(frozen=True)
class NormalizedFinding:
    severity: str
    category: str
    location: str | None
    message: str
    evidence: str | None = None


@dataclass
class AdapterResult:
    status: str = "completed"
    findings: list[NormalizedFinding] = field(default_factory=list)
    exit_code: int | None = 0
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


class ScannerAdapter(Protocol):
    name: str
    version: str

    def scan(self, root: Path, configuration: dict[str, Any]) -> AdapterResult: ...


def safe_extract_tar(archive: tarfile.TarFile, destination: Path) -> None:
    """Extract only regular files and directories beneath the destination."""
    destination = destination.resolve()
    for member in archive.getmembers():
        relative = PurePosixPath(member.name)
        if relative.is_absolute() or ".." in relative.parts or member.issym() or member.islnk():
            raise ValueError("Unsafe commit archive entry")
        if member.isdir():
            destination.joinpath(*relative.parts).mkdir(parents=True, exist_ok=True)
            continue
        if not member.isfile():
            raise ValueError("Unsafe commit archive entry")
        target = destination.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        resolved_target = target.resolve()
        if destination not in resolved_target.parents and resolved_target != destination:
            raise ValueError("Unsafe commit archive entry")
        source = archive.extractfile(member)
        if source is None:
            raise ValueError("Unsafe commit archive entry")
        target.write_bytes(source.read())


class DependencyManifestAdapter:
    name = "dependency-manifest"
    version = SCANNER_VERSION

    def scan(self, root: Path, configuration: dict[str, Any]) -> AdapterResult:
        findings: list[NormalizedFinding] = []
        for dependency in ExternalDependencyDetector().detect(root):
            path = Path(dependency.file_path)
            findings.append(NormalizedFinding(
                severity="info",
                category="external-dependency",
                location=f"{path.relative_to(root).as_posix()}:{dependency.line}",
                message=f"External dependency detected: {dependency.name}",
                evidence=dependency.evidence[:MAX_OUTPUT],
            ))
        for manifest in ("requirements.txt", "package.json", "pyproject.toml"):
            if (root / manifest).is_file():
                findings.append(NormalizedFinding(
                    severity="info", category="dependency-manifest", location=manifest,
                    message=f"Dependency manifest detected: {manifest}",
                ))
        return AdapterResult(findings=findings)


class ScannerService:
    def __init__(self, session: Session, adapters: dict[str, ScannerAdapter] | None = None) -> None:
        self.session = session
        self.adapters = adapters or {DependencyManifestAdapter.name: DependencyManifestAdapter()}

    def run(self, project_id: str, repo_path: str | Path, commit_sha: str,
            tool_name: str, configuration: dict[str, Any] | None, profile: dict[str, Any]) -> dict[str, Any]:
        config = configuration or {}
        validate_safe_metadata(config, "configuration")
        profile_name = str(profile.get("name", "DEFAULT"))
        profile_hash = str(profile.get("configuration_hash", configuration_hash(profile)))
        config_digest = configuration_hash(config)
        adapter = self.adapters.get(tool_name)
        version = adapter.version if adapter else SCANNER_VERSION
        existing = self.session.scalar(select(ScannerRun).where(
            ScannerRun.project_id == project_id,
            ScannerRun.commit_sha == commit_sha,
            ScannerRun.profile_name == profile_name,
            ScannerRun.tool_name == tool_name,
            ScannerRun.tool_version == version,
            ScannerRun.configuration_hash == config_digest,
        ))
        if existing:
            return self._response(existing)

        if self.session.scalar(select(CommitRecord).where(
            CommitRecord.project_id == project_id, CommitRecord.sha == commit_sha
        )) is None:
            raise ValueError(f"Commit is not persisted for project_id={project_id}: {commit_sha}")

        now = datetime.now(timezone.utc)
        run = ScannerRun(
            project_id=project_id, commit_sha=commit_sha, profile_name=profile_name,
            profile_configuration_hash=profile_hash, tool_name=tool_name, tool_version=version,
            configuration_hash=config_digest, configuration=json.dumps(config, sort_keys=True),
            status="queued", created_at=now, updated_at=now,
        )
        self.session.add(run)
        self.session.flush()
        if adapter is None:
            result = AdapterResult(status="unsupported", exit_code=None, error=f"Unsupported scanner tool: {tool_name}")
        else:
            run.status = "running"
            self.session.flush()
            try:
                with tempfile.TemporaryDirectory(prefix="codeoracle-scan-") as directory:
                    materialized = self._materialize_commit(repo_path, commit_sha, Path(directory))
                    result = adapter.scan(materialized, config)
            except subprocess.TimeoutExpired:
                result = AdapterResult(status="timeout", exit_code=None, error="Scanner timed out")
            except (subprocess.CalledProcessError, OSError, ValueError, RuntimeError) as exc:
                result = AdapterResult(status="failed", exit_code=getattr(exc, "returncode", None), error=str(exc))

        run.status = result.status if result.status in {"completed", "partial", "failed", "timeout", "unsupported"} else "failed"
        run.exit_code = result.exit_code
        run.stdout = self._safe_text(result.stdout)[:MAX_OUTPUT]
        run.stderr = self._safe_text(result.stderr)[:MAX_OUTPUT]
        run.error = self._safe_text(result.error)[:MAX_OUTPUT] if result.error else None
        run.findings = [ScannerFinding(
            severity=self._severity(finding.severity), category=finding.category[:128],
            location=finding.location, message=finding.message, evidence=self._safe_text(finding.evidence)[:MAX_OUTPUT] or None,
        ) for finding in result.findings]
        run.updated_at = datetime.now(timezone.utc)
        self.session.commit()
        return self._response(run)

    def list(self, project_id: str, commit_sha: str | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        query = select(ScannerRun).where(ScannerRun.project_id == project_id)
        if commit_sha:
            query = query.where(ScannerRun.commit_sha == commit_sha)
        return [self._response(item) for item in self.session.scalars(query.order_by(ScannerRun.created_at.desc()).offset(offset).limit(limit)).all()]

    def get(self, project_id: str, run_id: int) -> dict[str, Any]:
        run = self.session.scalar(select(ScannerRun).where(ScannerRun.project_id == project_id, ScannerRun.id == run_id))
        if run is None:
            raise ValueError(f"Unknown scanner run for project_id={project_id}: {run_id}")
        return self._response(run)

    def _materialize_commit(self, repo_path: str | Path, commit_sha: str, destination: Path) -> Path:
        command = ["git", "-C", str(Path(repo_path)), "archive", "--format=tar", commit_sha]
        result = subprocess.run(command, capture_output=True, check=True, timeout=60)
        archive_path = destination / "snapshot.tar"
        archive_path.write_bytes(result.stdout)
        root = destination / "root"
        root.mkdir()
        with tarfile.open(archive_path) as archive:
            safe_extract_tar(archive, root)
        archive_path.unlink(missing_ok=True)
        return root


    def _response(self, run: ScannerRun) -> dict[str, Any]:
        return {"id": run.id, "project_id": run.project_id, "commit_sha": run.commit_sha,
                "profile_name": run.profile_name, "profile_configuration_hash": run.profile_configuration_hash,
                "tool_name": run.tool_name, "tool_version": run.tool_version,
                "configuration_hash": run.configuration_hash, "configuration": json.loads(run.configuration),
                "status": run.status, "exit_code": run.exit_code, "stdout": run.stdout, "stderr": run.stderr,
                "error": run.error, "created_at": run.created_at, "updated_at": run.updated_at,
                "findings": [{"id": item.id, "severity": item.severity, "category": item.category,
                              "location": item.location, "message": item.message, "evidence": item.evidence}
                             for item in run.findings]}

    def _severity(self, value: str) -> str:
        return value.lower() if value.lower() in {"info", "low", "medium", "high", "critical"} else "info"

    def _safe_text(self, value: str | None) -> str:
        if not value:
            return ""
        value = re.sub(r"(?i)(authorization\s*:\s*(?:bearer\s+)?)[^\s]+", r"\1[REDACTED]", value)
        return re.sub(r"(?i)(?:token|password|secret|api[_-]?key)\s*[:=]\s*[^\s]+", "[REDACTED]", value)
