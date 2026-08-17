from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import settings


class ProjectRegistry:
    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else settings.data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = self.data_dir / "project-registry.json"
        if not self.registry_path.exists() or self.registry_path.read_text(encoding="utf-8").strip() == "":
            self.registry_path.write_text("[]", encoding="utf-8")

    def list_projects(self) -> list[dict[str, Any]]:
        projects = self._read_registry()
        normalized: list[dict[str, Any]] = []
        for project in projects:
            normalized.append(
                {
                    "name": project.get("name") or Path(project.get("path", "")).name,
                    "path": str(project.get("path", "")).replace("\\", "/"),
                    "active": bool(project.get("active", True)),
                    "last_analyzed_at": project.get("last_analyzed_at"),
                    "historical_commits": int(project.get("historical_commits", 0)),
                }
            )
        return normalized

    def register_project(self, name: str | None, repo_path: str) -> dict[str, Any]:
        resolved_path = str(Path(repo_path).expanduser().resolve())
        if not Path(resolved_path).exists():
            raise FileNotFoundError(f"Repository path does not exist: {repo_path}")

        if subprocess.run(["git", "-C", resolved_path, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True).returncode != 0:
            raise ValueError(f"Path is not a Git repository: {repo_path}")

        project_name = (name or Path(resolved_path).name).strip() or Path(resolved_path).name
        projects = self._read_registry()
        for project in projects:
            if str(project.get("path", "")).rstrip("/") == resolved_path.rstrip("/"):
                project["name"] = project_name
                project["active"] = True
                project["last_analyzed_at"] = project.get("last_analyzed_at") or datetime.now(timezone.utc).isoformat()
                self._write_registry(projects)
                return project

        project = {
            "name": project_name,
            "path": resolved_path,
            "active": True,
            "last_analyzed_at": datetime.now(timezone.utc).isoformat(),
            "historical_commits": 0,
        }
        projects.append(project)
        self._write_registry(projects)
        return project

    def bootstrap_history(self, repo_path: str, max_commits: int = 200) -> dict[str, Any]:
        resolved_path = str(Path(repo_path).expanduser().resolve())
        if not Path(resolved_path).exists():
            raise FileNotFoundError(f"Repository path does not exist: {repo_path}")

        if subprocess.run(["git", "-C", resolved_path, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True).returncode != 0:
            raise ValueError(f"Path is not a Git repository: {repo_path}")

        head_check = subprocess.run(["git", "-C", resolved_path, "rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
        if head_check.returncode != 0:
            return {
                "repo_path": resolved_path,
                "commits_analyzed": 0,
                "history": [],
            }

        result = subprocess.run(
            ["git", "-C", resolved_path, "rev-list", "--max-count", str(max_commits), "--reverse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        commit_ids = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        history: list[dict[str, Any]] = []

        for commit_sha in commit_ids:
            show = subprocess.run(
                [
                    "git",
                    "-C",
                    resolved_path,
                    "show",
                    "--pretty=format:%H%x09%an%x09%ad%x09%s",
                    "--date=iso-strict",
                    "--numstat",
                    "-n",
                    "1",
                    commit_sha,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            lines = [line for line in show.stdout.splitlines() if line.strip()]
            if not lines:
                continue
            meta = lines[0].split("\t")
            if len(meta) < 4:
                continue
            files: list[dict[str, Any]] = []
            for line in lines[1:]:
                parts = line.split("\t")
                if len(parts) < 3:
                    continue
                added_raw, deleted_raw, *path_parts = parts
                path = "\t".join(path_parts)
                if path == "-":
                    continue
                files.append(
                    {
                        "path": path,
                        "added": int(added_raw) if added_raw != "-" else 0,
                        "deleted": int(deleted_raw) if deleted_raw != "-" else 0,
                    }
                )

            history.append(
                {
                    "sha": meta[0],
                    "author": meta[1],
                    "date": meta[2],
                    "summary": meta[3],
                    "files_changed": files,
                }
            )

        projects = self._read_registry()
        for project in projects:
            if str(project.get("path", "")).rstrip("/") == resolved_path.rstrip("/"):
                project["last_analyzed_at"] = datetime.now(timezone.utc).isoformat()
                project["historical_commits"] = len(history)
                self._write_registry(projects)
                break

        return {
            "repo_path": resolved_path,
            "commits_analyzed": len(history),
            "history": history,
        }

    def _read_registry(self) -> list[dict[str, Any]]:
        try:
            payload = json.loads(self.registry_path.read_text(encoding="utf-8") or "[]")
        except json.JSONDecodeError:
            payload = []
        return payload if isinstance(payload, list) else []

    def _write_registry(self, projects: list[dict[str, Any]]) -> None:
        self.registry_path.write_text(json.dumps(projects, indent=2), encoding="utf-8")
