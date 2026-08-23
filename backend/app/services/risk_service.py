from __future__ import annotations

import json
from statistics import median
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.defects import DefectRecord
from app.models.features import FeatureRecord
from app.models.history import CommitRecord
from app.models.risk import RiskAssessmentRecord

ASSESSMENT_VERSION = "baseline-v1"


class BaselineRiskService:
    """Explainable, deterministic scoring; scores are ordinal risk indicators, not probabilities."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def calculate(self, project_id: str, commit_sha: str, profile: dict[str, Any] | None = None) -> dict[str, Any]:
        profile_name = (profile or {}).get("name", "DEFAULT")
        profile_hash = (profile or {}).get("configuration_hash", "")
        feature = self.session.scalar(select(FeatureRecord).where(
            FeatureRecord.project_id == project_id, FeatureRecord.commit_sha == commit_sha,
            FeatureRecord.feature_version == "historical-v1",
            FeatureRecord.profile_name == profile_name, FeatureRecord.profile_configuration_hash == profile_hash,
        ))
        if feature is None:
            raise ValueError(f"No feature record found for project_id={project_id}, commit_sha={commit_sha}")
        commit = self.session.scalar(select(CommitRecord).where(
            CommitRecord.project_id == project_id, CommitRecord.sha == commit_sha,
        ))
        if commit is None:
            raise ValueError(f"Commit is not persisted for project_id={project_id}: {commit_sha}")

        historical_features = self.session.scalars(select(FeatureRecord).where(
            FeatureRecord.project_id == project_id, FeatureRecord.feature_version == "historical-v1",
            FeatureRecord.commit_sha != commit_sha,
            FeatureRecord.profile_name == profile_name, FeatureRecord.profile_configuration_hash == profile_hash,
        ).order_by(FeatureRecord.commit_sha)).all()
        defects = self._confirmed_defects(project_id, commit, feature)
        current = json.loads(feature.features)
        assessment = self._build(project_id, commit_sha, feature, current, historical_features, defects)
        existing = self.session.scalar(select(RiskAssessmentRecord).where(
            RiskAssessmentRecord.project_id == project_id, RiskAssessmentRecord.commit_sha == commit_sha,
            RiskAssessmentRecord.assessment_version == ASSESSMENT_VERSION,
            RiskAssessmentRecord.profile_name == profile_name, RiskAssessmentRecord.profile_configuration_hash == profile_hash,
        ))
        now = datetime.now(timezone.utc)
        if existing is None:
            existing = RiskAssessmentRecord(project_id=project_id, commit_sha=commit_sha,
                                            assessment_version=ASSESSMENT_VERSION,
                                            assessment=json.dumps(assessment, sort_keys=True, separators=(",", ":")),
                                            created_at=now, updated_at=now)
            existing.profile_id = feature.profile_id
            existing.profile_name = feature.profile_name
            existing.profile_configuration_hash = feature.profile_configuration_hash
            existing.profile_configuration_version = feature.profile_configuration_version
            self.session.add(existing)
        else:
            existing.assessment = json.dumps(assessment, sort_keys=True, separators=(",", ":"))
            existing.updated_at = now
        self.session.commit()
        return {"project_id": project_id, "commit_sha": commit_sha,
                "assessment_version": ASSESSMENT_VERSION, "profile_name": existing.profile_name,
                "profile_configuration_hash": existing.profile_configuration_hash,
                "profile_configuration_version": existing.profile_configuration_version, **assessment}

    def retrieve(self, project_id: str, commit_sha: str, profile: dict[str, Any] | None = None) -> dict[str, Any]:
        profile_name = (profile or {}).get("name", "DEFAULT")
        profile_hash = (profile or {}).get("configuration_hash", "")
        record = self.session.scalar(select(RiskAssessmentRecord).where(
            RiskAssessmentRecord.project_id == project_id, RiskAssessmentRecord.commit_sha == commit_sha,
            RiskAssessmentRecord.assessment_version == ASSESSMENT_VERSION,
            RiskAssessmentRecord.profile_name == profile_name, RiskAssessmentRecord.profile_configuration_hash == profile_hash,
        ))
        if record is None:
            raise ValueError(f"No risk assessment found for project_id={project_id}, commit_sha={commit_sha}")
        return {"project_id": record.project_id, "commit_sha": record.commit_sha,
                "assessment_version": record.assessment_version, "profile_name": record.profile_name,
                "profile_configuration_hash": record.profile_configuration_hash,
                "profile_configuration_version": record.profile_configuration_version, **json.loads(record.assessment)}

    def _confirmed_defects(self, project_id: str, commit: CommitRecord, feature: FeatureRecord) -> list[DefectRecord]:
        paths = {item.get("path") for item in json.loads(feature.features).get("files", [])}
        defects = self.session.scalars(select(DefectRecord).where(
            DefectRecord.project_id == project_id, DefectRecord.source.in_(["manual", "confirmed"]),
        ).order_by(DefectRecord.id)).all()
        result = []
        for defect in defects:
            matching_path = any(location.path in paths for location in defect.locations)
            prior_fix = any(link.commit_sha != commit.sha for link in defect.fixing_commits)
            if matching_path and prior_fix:
                result.append(defect)
        return result

    def _build(self, project_id: str, commit_sha: str, feature_record: FeatureRecord,
               payload: dict[str, Any], historical: list[FeatureRecord], defects: list[DefectRecord]) -> dict[str, Any]:
        commit = payload["commit"]
        files = payload["files"]
        values = [item["features"] for item in files]
        def value(name: str) -> list[float]:
            return [float(item[name]["value"]) for item in values if item[name]["value"] is not None]

        churn = float(commit["churn"]["value"]) if commit["churn"]["available"] else None
        historical_churn = [json.loads(item.features)["commit"]["churn"]["value"]
                            for item in historical
                            if json.loads(item.features)["commit"]["churn"]["available"]]
        churn_baseline = median(historical_churn) if historical_churn else 0
        touched = float(commit["files_touched"]["value"] or 0)
        complexity = commit["complexity_delta"]["value"]
        frequency = value("change_frequency")
        fan_out = value("dependency_fan_out")
        proximity = commit["external_dependency_proximity"]["value"]
        churn_signal = min(churn or 0, max(100.0, churn_baseline * 2)) / max(100.0, churn_baseline * 2)
        regression = min(100.0, (churn_signal * 35) + (min(touched, 20) / 20 * 15)
                         + (min(abs(float(complexity or 0)), 100) / 100 * 20)
                         + (min(sum(frequency) / len(frequency) if frequency else 0, 20) / 20 * 15)
                         + min(len(defects), 5) / 5 * 25)
        dependency = None if proximity is None or not fan_out else min(100.0, float(proximity) * 60 + min(sum(fan_out) / len(fan_out), 20) / 20 * 40)
        security_defects = [defect for defect in defects if any("security" in item.lower() for item in json.loads(defect.categories))]
        security = min(100.0, len(security_defects) / 3 * 100) if security_defects else 0.0
        dimensions = {"security_risk": self._dimension(security, "confirmed security defects", security_defects),
                      "regression_risk": self._dimension(regression, "churn, file scope, complexity, change frequency, and confirmed defects", defects),
                      "test_impact_risk": {"score": None, "category": "unavailable", "factors": [], "evidence": [], "reason": "No persisted test impact data"},
                      "dependency_risk": self._dimension(dependency, "external dependency proximity and fan-out", [])}
        available = [item["score"] for item in dimensions.values() if item["score"] is not None]
        score = round(sum(available) / len(available), 2) if available else 0.0
        completeness = round(sum(1 for item in commit.values() if item.get("available")) / max(len(commit), 1), 2)
        cold_start = not historical and not defects
        evidence = [{"type": "feature_record", "id": feature_record.id}] + [
            {"type": "historical_feature_record", "id": item.id} for item in historical
        ]
        for dimension in dimensions.values():
            dimension["evidence"] = evidence + dimension["evidence"]
        return {"risk_score": score, "risk_category": self._category(score), "score_kind": "ordinal_baseline",
                "cold_start": cold_start, "dimensions": dimensions,
                "data_completeness": completeness, "confidence": round(completeness * (0.5 if cold_start else 1.0), 2),
                "data_freshness": {"feature_record_updated_at": feature_record.updated_at.isoformat(),
                                   "latest_historical_feature_updated_at": max(
                                       (item.updated_at for item in historical), default=None
                                   ).isoformat() if historical else None,
                                   "latest_confirmed_defect_updated_at": max(
                                       (item.updated_at for item in defects), default=None
                                   ).isoformat() if defects else None,
                                   "historical_feature_records": len(historical),
                                   "confirmed_defect_records": len(defects)}}

    def _dimension(self, score: float | None, factor: str, defects: list[DefectRecord]) -> dict[str, Any]:
        return {"score": round(score, 2) if score is not None else None,
                "category": self._category(score) if score is not None else "unavailable",
                "factors": [factor] if score is not None else [],
                "evidence": [{"type": "defect", "id": defect.id} for defect in defects]}

    def _category(self, score: float | None) -> str:
        if score is None:
            return "unavailable"
        return "high" if score >= 60 else "medium" if score >= 25 else "low"
