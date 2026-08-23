from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.profiles import AnalysisProfile

DEFAULT_PROFILE = {
    "name": "DEFAULT", "domain": "DEV", "scanner_selection": {}, "analyzer_selection": {"tree_sitter": "v1"},
    "analysis_depth": "standard", "resource_limits": {"max_files": 10000, "max_seconds": 300, "max_memory_mb": 1024},
    "retention_policy": "retain", "failure_policy": "partial", "enabled": True, "ci_mode": False, "non_interactive": True,
    "configuration_version": 1,
}
_SECRET_KEY = re.compile(r"(?:secret|password|passwd|token|api[_-]?key|private[_-]?key|credential)", re.I)
_PROFILE_NAME = re.compile(r"^[A-Z][A-Z0-9_-]{1,63}$")


def configuration_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_safe_metadata(value: Any, path: str = "metadata") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if _SECRET_KEY.search(str(key)):
                raise ValueError(f"Secret-like configuration key is not allowed: {path}.{key}")
            validate_safe_metadata(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            validate_safe_metadata(item, f"{path}[{index}]")
    elif isinstance(value, str) and (_SECRET_KEY.search(value) or value.startswith(("$", "env:", "ENV:"))):
        raise ValueError(f"Secret-like or raw environment value is not allowed: {path}")


class ProfileService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list(self, project_id: str) -> list[dict[str, Any]]:
        return [self._response(item) for item in self.session.scalars(
            select(AnalysisProfile).where(AnalysisProfile.project_id == project_id).order_by(AnalysisProfile.name)
        ).all()]

    def get(self, project_id: str, name: str) -> dict[str, Any]:
        profile = self.session.scalar(select(AnalysisProfile).where(
            AnalysisProfile.project_id == project_id, AnalysisProfile.name == name.upper()))
        if profile is None:
            raise ValueError(f"Unknown analysis profile for project_id={project_id}: {name}")
        return self._response(profile)

    def save(self, project_id: str, data: dict[str, Any], name: str | None = None) -> dict[str, Any]:
        data = dict(data)
        profile_name = (name or data.pop("name", "")).strip().upper()
        domain = str(data.pop("domain", profile_name)).upper()
        if not _PROFILE_NAME.fullmatch(profile_name):
            raise ValueError("Profile name must be 2-64 uppercase letters, digits, '_' or '-'.")
        if domain not in {"DEV", "INT", "PRE"}:
            raise ValueError("Profile domain must be one of DEV, INT, or PRE.")
        depth = data.get("analysis_depth", "standard")
        if depth not in {"shallow", "standard", "deep"}:
            raise ValueError("analysis_depth must be shallow, standard, or deep.")
        for key in ("scanner_selection", "analyzer_selection", "resource_limits"):
            data.setdefault(key, {})
            validate_safe_metadata(data[key], key)
        for key in ("retention_policy", "failure_policy"):
            data.setdefault(key, "retain" if key == "retention_policy" else "partial")
        data.setdefault("enabled", True)
        data.setdefault("ci_mode", False)
        data.setdefault("non_interactive", True)
        data.setdefault("configuration_version", 1)
        identity = {"name": profile_name, "domain": domain, **data}
        digest = configuration_hash(identity)
        current = self.session.scalar(select(AnalysisProfile).where(
            AnalysisProfile.project_id == project_id, AnalysisProfile.name == profile_name))
        now = datetime.now(timezone.utc)
        if current is None:
            current = AnalysisProfile(project_id=project_id, name=profile_name, created_at=now)
            self.session.add(current)
        current.domain = domain
        current.scanner_selection = json.dumps(data["scanner_selection"], sort_keys=True, separators=(",", ":"))
        current.analyzer_selection = json.dumps(data["analyzer_selection"], sort_keys=True, separators=(",", ":"))
        current.analysis_depth = depth
        current.resource_limits = json.dumps(data["resource_limits"], sort_keys=True, separators=(",", ":"))
        current.retention_policy = str(data["retention_policy"])
        current.failure_policy = str(data["failure_policy"])
        current.enabled = bool(data["enabled"])
        current.ci_mode = bool(data["ci_mode"])
        current.non_interactive = bool(data["non_interactive"])
        current.configuration_version = int(data["configuration_version"])
        current.configuration_hash = digest
        current.updated_at = now
        self.session.commit()
        return self._response(current)

    def delete(self, project_id: str, name: str) -> None:
        profile = self.session.scalar(select(AnalysisProfile).where(
            AnalysisProfile.project_id == project_id, AnalysisProfile.name == name.upper()))
        if profile is None:
            raise ValueError(f"Unknown analysis profile for project_id={project_id}: {name}")
        self.session.delete(profile)
        self.session.commit()

    def _response(self, profile: AnalysisProfile) -> dict[str, Any]:
        return {"id": profile.id, "project_id": profile.project_id, "name": profile.name, "domain": profile.domain,
                "scanner_selection": json.loads(profile.scanner_selection), "analyzer_selection": json.loads(profile.analyzer_selection),
                "analysis_depth": profile.analysis_depth, "resource_limits": json.loads(profile.resource_limits),
                "retention_policy": profile.retention_policy, "failure_policy": profile.failure_policy, "enabled": profile.enabled,
                "ci_mode": profile.ci_mode, "non_interactive": profile.non_interactive,
                "configuration_hash": profile.configuration_hash, "configuration_version": profile.configuration_version,
                "created_at": profile.created_at, "updated_at": profile.updated_at}
