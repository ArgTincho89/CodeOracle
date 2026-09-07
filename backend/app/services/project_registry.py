from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Type
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.core.database import Base, _migrate_graph_columns, _migrate_profile_columns, _migrate_qa_oracle_tables
from app.models import history  # noqa: F401
from app.services.history_service import HistoryService
from app.services.analysis_service import AnalysisService
from app.services.graph_builder import GraphBuilder
from app.services.history_api_service import HistoryApiService
from app.services.feature_service import HistoricalFeatureService
from app.services.defect_service import DefectService
from app.services.szz_service import SzzCandidateService
from app.services.risk_service import BaselineRiskService
from app.models.profiles import AnalysisProfile
from app.services.profile_service import DEFAULT_PROFILE, ProfileService, configuration_hash
from app.services.scanner_service import ScannerService
from app.services.evaluation_service import RiskEvaluationService


class ProjectRegistry:
    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else settings.data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.data_dir / "project-registry.json"
        if not self.registry_path.exists() or self.registry_path.read_text(encoding="utf-8").strip() == "":
            self.registry_path.write_text("[]", encoding="utf-8")
        self.db_engine = create_engine(f"sqlite:///{self.data_dir / 'codeoracle.db'}", future=True)
        Base.metadata.create_all(bind=self.db_engine)
        _migrate_graph_columns(self.db_engine)
        _migrate_profile_columns(self.db_engine)
        _migrate_qa_oracle_tables(self.db_engine)
        self.session_factory = sessionmaker(bind=self.db_engine, autocommit=False, autoflush=False)
        self._services: dict[str, Any] = {}

    def register_service(self, service_name: str, service_class: Type, *args: Any, **kwargs: Any) -> None:
        """Register a service for lazy instantiation.

        The first call to ``get_service`` creates and caches the instance.
        """
        self._services[service_name] = (service_class, args, kwargs)

    def get_service(self, service_name: str) -> Any:
        """Return a cached service instance, creating it on first access."""
        entry = self._services.get(service_name)
        if entry is None:
            raise KeyError(f"Service '{service_name}' is not registered")
        if isinstance(entry, tuple):
            service_class, args, kwargs = entry
            instance = service_class(*args, **kwargs)
            self._services[service_name] = instance
            return instance
        return entry

    def list_projects(self) -> list[dict[str, Any]]:
        projects = self._read_registry()
        normalized: list[dict[str, Any]] = []
        for project in projects:
            normalized.append(
                {
                    "project_id": project["project_id"],
                    "name": project["name"],
                    "repo_path": project["path"].replace("\\", "/"),
                    "state": {
                        "active": bool(project.get("active", True)),
                        "last_analyzed_at": project.get("last_analyzed_at"),
                        "historical_commits": int(project.get("historical_commits", 0)),
                    },
                }
            )
        return normalized

    def register_project(self, name: str | None, repo_path: str) -> dict[str, Any]:
        resolved_path = self._canonical_repository_path(repo_path)
        projects = self._read_registry()
        project_name = (name or Path(resolved_path).name).strip() or Path(resolved_path).name
        for project in projects:
            if project["path"] == resolved_path:
                project["name"] = project_name
                project["active"] = True
                project["last_analyzed_at"] = project.get("last_analyzed_at") or datetime.now(timezone.utc).isoformat()
                self._write_registry(projects)
                return self._format_project(project)

        project = {
            "project_id": str(uuid4()),
            "name": project_name,
            "path": resolved_path,
            "active": True,
            "last_analyzed_at": datetime.now(timezone.utc).isoformat(),
            "historical_commits": 0,
        }
        projects.append(project)
        self._write_registry(projects)
        return self._format_project(project)

    def bootstrap_history(self, project_id: str, max_commits: int = 200) -> dict[str, Any]:
        project = self._project_by_id(project_id)
        resolved_path = project["path"]
        if not Path(resolved_path).exists():
            raise FileNotFoundError(f"Repository path does not exist: {resolved_path}")

        with self.session_factory() as session:
            result = HistoryService(session).ingest(project_id, resolved_path, max_commits=max_commits)

        projects = self._read_registry()
        project = next(project for project in projects if project.get("project_id") == project_id)
        project["last_analyzed_at"] = datetime.now(timezone.utc).isoformat()
        project["historical_commits"] = result["commits_analyzed"]
        self._write_registry(projects)

        return result

    def stored_history(self, project_id: str, limit: int = 200, offset: int = 0, file_limit: int = 200) -> dict[str, Any]:
        project = self._project_by_id(project_id)
        with self.session_factory() as session:
            return HistoryService(session).retrieve_project(project_id, project["path"], limit, offset, file_limit)

    def _read_registry(self) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self.registry_path.read_text(encoding="utf-8") or "[]")
        except json.JSONDecodeError as exc:
            raise ValueError(f"Project registry is invalid JSON: {self.registry_path}") from exc
        if not isinstance(payload, list):
            raise ValueError(f"Project registry must contain a list: {self.registry_path}")
        changed = False
        for project in payload:
            if "project_id" not in project:
                project["project_id"] = str(uuid4())
                changed = True
            if "path" in project:
                canonical_path = str(Path(project["path"]).expanduser().resolve())
                if project["path"] != canonical_path:
                    project["path"] = canonical_path
                    changed = True
            if "name" not in project:
                project["name"] = Path(project.get("path", "")).name
                changed = True
        if changed:
            self._write_registry(payload)
        return payload

    def _project_by_id(self, project_id: str) -> dict[str, Any]:
        for project in self._read_registry():
            if project.get("project_id") == project_id:
                return project
        raise ValueError(f"Unknown project_id: {project_id}")

    def _format_project(self, project: dict[str, Any]) -> dict[str, Any]:
        return {
            "project_id": project["project_id"],
            "name": project["name"],
            "repo_path": project["path"].replace("\\", "/"),
            "state": {
                "active": bool(project.get("active", True)),
                "last_analyzed_at": project.get("last_analyzed_at"),
                "historical_commits": int(project.get("historical_commits", 0)),
            },
        }

    def sync_history(self, project_id: str, ref: str = "HEAD", batch_size: int = 50) -> dict[str, Any]:
        project = self._project_by_id(project_id)
        if not Path(project["path"]).exists():
            raise FileNotFoundError(f"Repository path does not exist: {project['path']}")
        with self.session_factory() as session:
            return HistoryService(session).sync(project_id, project["path"], ref=ref, batch_size=batch_size)

    def sync_status(self, project_id: str, ref: str = "HEAD") -> dict[str, Any]:
        project = self._project_by_id(project_id)
        with self.session_factory() as session:
            return HistoryService(session).sync_status(project_id, project["path"], ref=ref)

    def analyze_commit(self, project_id: str, commit_sha: str, configuration: dict[str, Any] | None = None,
                       profile_name: str | None = None) -> dict[str, Any]:
        project = self._project_by_id(project_id)
        with self.session_factory() as session:
            profile = self._profile(session, project_id, profile_name)
            return AnalysisService(session).analyze(project_id, project["path"], commit_sha, configuration, profile)

    def list_profiles(self, project_id: str) -> list[dict[str, Any]]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return ProfileService(session).list(project_id)

    def save_profile(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return ProfileService(session).save(project_id, data)

    def delete_profile(self, project_id: str, name: str) -> None:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            ProfileService(session).delete(project_id, name)

    def analysis_status(self, project_id: str, commit_sha: str, configuration: dict[str, Any] | None = None,
                        profile_name: str | None = None, file_limit: int = 200, file_offset: int = 0) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return AnalysisService(session).retrieve(project_id, commit_sha, configuration, self._profile(session, project_id, profile_name), file_limit, file_offset)

    def build_commit_graph(self, project_id: str, commit_sha: str, configuration: dict[str, Any] | None = None) -> dict[str, Any]:
        project = self._project_by_id(project_id)
        with self.session_factory() as session:
            if session.query(history.CommitRecord).filter_by(project_id=project_id, sha=commit_sha).first() is None:
                raise ValueError(f"Commit is not persisted for project_id={project_id}: {commit_sha}")
        return GraphBuilder(self.session_factory).build(project["path"], project_id, commit_sha, configuration)

    def graph_status(self, project_id: str, commit_sha: str, configuration: dict[str, Any] | None = None, node_limit: int = 500, node_offset: int = 0, edge_limit: int = 1000, edge_offset: int = 0) -> dict[str, Any]:
        self._project_by_id(project_id)
        return GraphBuilder(self.session_factory).retrieve(project_id, commit_sha, configuration, node_limit, node_offset, edge_limit, edge_offset)

    def calculate_features(self, project_id: str, commit_sha: str, profile_name: str | None = None) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return HistoricalFeatureService(session).calculate(project_id, commit_sha, self._profile(session, project_id, profile_name))

    def feature_status(self, project_id: str, commit_sha: str, profile_name: str | None = None) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return HistoricalFeatureService(session).retrieve(project_id, commit_sha, self._profile(session, project_id, profile_name))

    def calculate_risk(self, project_id: str, commit_sha: str, profile_name: str | None = None) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return BaselineRiskService(session).calculate(project_id, commit_sha, self._profile(session, project_id, profile_name))

    def _profile(self, session, project_id: str, name: str | None) -> dict[str, Any]:
        if name:
            return ProfileService(session).get(project_id, name)
        return {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}

    def risk_status(self, project_id: str, commit_sha: str, profile_name: str | None = None) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return BaselineRiskService(session).retrieve(project_id, commit_sha, self._profile(session, project_id, profile_name))

    def run_evaluation(self, project_id: str, configuration: dict[str, Any] | None = None,
                       profile_name: str | None = None) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return RiskEvaluationService(session).run(project_id, configuration, profile_name)

    def evaluation_status(self, project_id: str, configuration: dict[str, Any] | None = None,
                          profile_name: str | None = None) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return RiskEvaluationService(session).retrieve(project_id, configuration, profile_name)

    def run_scanner(self, project_id: str, commit_sha: str, tool_name: str,
                    configuration: dict[str, Any] | None = None,
                    profile_name: str | None = None) -> dict[str, Any]:
        project = self._project_by_id(project_id)
        with self.session_factory() as session:
            profile = self._profile(session, project_id, profile_name)
            return ScannerService(session).run(project_id, project["path"], commit_sha, tool_name, configuration, profile)

    def list_scanner_runs(self, project_id: str, commit_sha: str | None = None, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return ScannerService(session).list(project_id, commit_sha, limit, offset)

    def get_scanner_run(self, project_id: str, run_id: int) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return ScannerService(session).get(project_id, run_id)

    def latest_graph(self, project_id: str, node_limit: int = 500, node_offset: int = 0, edge_limit: int = 1000, edge_offset: int = 0) -> dict[str, Any]:
        self._project_by_id(project_id)
        return GraphBuilder(self.session_factory).retrieve_latest(project_id, node_limit=node_limit, node_offset=node_offset, edge_limit=edge_limit, edge_offset=edge_offset)

    def commit_detail(self, project_id: str, commit_sha: str, file_limit: int = 200, file_offset: int = 0) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return HistoryApiService(session).commit_detail(project_id, commit_sha, file_limit, file_offset)

    def compare_commits(self, project_id: str, base_sha: str, target_sha: str, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return HistoryApiService(session).compare(project_id, base_sha, target_sha, limit, offset)

    def create_defect(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return DefectService(session).create(project_id, data)

    def retrieve_defect(self, project_id: str, defect_id: int) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return DefectService(session).get(project_id, defect_id)

    def list_defects(self, project_id: str) -> list[dict[str, Any]]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return DefectService(session).list(project_id)

    def update_defect(self, project_id: str, defect_id: int, data: dict[str, Any]) -> dict[str, Any]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return DefectService(session).update(project_id, defect_id, data)

    def generate_defect_candidates(self, project_id: str, defect_id: int | None = None) -> dict[str, Any]:
        project = self._project_by_id(project_id)
        with self.session_factory() as session:
            return SzzCandidateService(session).generate(project_id, project["path"], defect_id)

    def list_defect_candidates(self, project_id: str, defect_id: int | None = None) -> list[dict[str, Any]]:
        self._project_by_id(project_id)
        with self.session_factory() as session:
            return SzzCandidateService(session).list(project_id, defect_id)

    def _canonical_repository_path(self, repo_path: str) -> str:
        candidate = Path(repo_path).expanduser().resolve()
        if not candidate.exists():
            raise FileNotFoundError(f"Repository path does not exist: {repo_path}")
        if settings.enforce_repo_allowlist:
            roots = tuple(Path(root).expanduser().resolve() for root in settings.allowed_repository_roots)
            if self.data_dir != settings.data_dir:
                roots += (self.data_dir.parent.resolve(),)
            if not any(candidate == root or root in candidate.parents for root in roots):
                allowed = ", ".join(str(root) for root in roots)
                raise ValueError(f"Repository path is outside configured allowed roots. Allowed roots: {allowed}")
        result = subprocess.run(
            ["git", "-C", str(candidate), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise ValueError(f"Path is not a Git repository: {repo_path}")
        return str(Path(result.stdout.strip()).resolve())

    def _write_registry(self, projects: list[dict[str, Any]]) -> None:
        self.registry_path.write_text(json.dumps(projects, indent=2), encoding="utf-8")
