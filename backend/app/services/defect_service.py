from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.defects import DefectFixingCommitRecord, DefectLabelRecord, DefectLocationRecord, DefectRecord
from app.models.history import CommitRecord


class DefectService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, project_id: str, data: dict[str, Any]) -> dict[str, Any]:
        self._validate_commits(project_id, data.get("fixing_commits", []))
        now = datetime.now(timezone.utc)
        defect = DefectRecord(
            project_id=project_id,
            title=data["title"],
            created_at=now,
            updated_at=now,
        )
        self.session.add(defect)
        self.session.flush()
        self._apply(defect, data, replace_relations=True)
        self.session.commit()
        return self._response(defect)

    def get(self, project_id: str, defect_id: int) -> dict[str, Any]:
        defect = self._defect(project_id, defect_id)
        return self._response(defect)

    def list(self, project_id: str) -> list[dict[str, Any]]:
        defects = self.session.scalars(select(DefectRecord).where(DefectRecord.project_id == project_id).order_by(DefectRecord.id)).all()
        return [self._response(defect) for defect in defects]

    def update(self, project_id: str, defect_id: int, data: dict[str, Any]) -> dict[str, Any]:
        defect = self._defect(project_id, defect_id)
        if "fixing_commits" in data:
            self._validate_commits(project_id, data["fixing_commits"])
        self._apply(defect, data, replace_relations=False)
        defect.updated_at = datetime.now(timezone.utc)
        self.session.commit()
        return self._response(defect)

    def _defect(self, project_id: str, defect_id: int) -> DefectRecord:
        defect = self.session.scalar(select(DefectRecord).where(DefectRecord.project_id == project_id, DefectRecord.id == defect_id))
        if defect is None:
            raise ValueError(f"Defect not found for project_id={project_id}: {defect_id}")
        return defect

    def _validate_commits(self, project_id: str, shas: list[str]) -> None:
        unique_shas = list(dict.fromkeys(shas))
        found = set(self.session.scalars(select(CommitRecord.sha).where(CommitRecord.project_id == project_id, CommitRecord.sha.in_(unique_shas))).all()) if unique_shas else set()
        missing = [sha for sha in unique_shas if sha not in found]
        if missing:
            raise ValueError(f"Fixing commits are not persisted for project_id={project_id}: {', '.join(missing)}")

    def _apply(self, defect: DefectRecord, data: dict[str, Any], replace_relations: bool) -> None:
        for field in ("title", "description", "status", "severity", "root_cause", "confidence", "source"):
            if field in data:
                setattr(defect, field, data[field])
        for field in ("categories", "environments", "provenance"):
            if field in data:
                setattr(defect, field, json.dumps(data[field], sort_keys=True))
        if replace_relations or "labels" in data:
            defect.labels.clear()
            for label in data.get("labels", []):
                value = {"name": label} if isinstance(label, str) else label
                defect.labels.append(DefectLabelRecord(**{**value, "evidence": json.dumps(value.get("evidence", {}), sort_keys=True)}))
        if replace_relations or "fixing_commits" in data:
            defect.fixing_commits.clear()
            defect.fixing_commits.extend(DefectFixingCommitRecord(commit_sha=sha) for sha in dict.fromkeys(data.get("fixing_commits", [])))
        if replace_relations or "affected_paths" in data or "affected_symbols" in data:
            defect.locations.clear()
            paths = data.get("affected_paths", [])
            symbols = data.get("affected_symbols", [])
            defect.locations.extend(DefectLocationRecord(path=path) for path in dict.fromkeys(paths))
            defect.locations.extend(DefectLocationRecord(**symbol) for symbol in symbols)

    def _response(self, defect: DefectRecord) -> dict[str, Any]:
        return {
            "id": defect.id, "project_id": defect.project_id, "title": defect.title, "description": defect.description,
            "status": defect.status, "severity": defect.severity, "categories": json.loads(defect.categories),
            "environments": json.loads(defect.environments), "root_cause": defect.root_cause, "confidence": defect.confidence,
            "source": defect.source, "provenance": json.loads(defect.provenance),
            "labels": [{"name": label.name, "source": label.source, "confirmed": label.confirmed, "confidence": label.confidence, "evidence": json.loads(label.evidence)} for label in defect.labels],
            "fixing_commits": [commit.commit_sha for commit in defect.fixing_commits],
            "affected_paths": [location.path for location in defect.locations if location.symbol is None and location.line is None],
            "affected_symbols": [{"path": location.path, "symbol": location.symbol, "line": location.line} for location in defect.locations if location.symbol is not None or location.line is not None],
            "created_at": defect.created_at, "updated_at": defect.updated_at,
        }
