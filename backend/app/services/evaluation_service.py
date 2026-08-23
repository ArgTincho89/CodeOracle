from __future__ import annotations

import json
from datetime import datetime, timezone
from hashlib import sha256
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.defects import DefectRecord
from app.models.evaluation import EvaluationReportRecord
from app.models.features import FeatureRecord
from app.models.history import CommitRecord
from app.services.predictor import RiskPredictor

PREDICTOR_VERSION = "explainable-v1"
MIN_CALIBRATION_SAMPLE = 5


class RiskEvaluationService:
    """Time-ordered, label-safe evaluation for the deterministic risk predictor."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.predictor = RiskPredictor()

    def run(self, project_id: str, configuration: dict[str, Any] | None = None,
            profile_name: str | None = None) -> dict[str, Any]:
        configuration = configuration or {}
        config_hash = sha256(json.dumps(configuration, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        selected_profile = profile_name or "DEFAULT"
        features = self.session.scalars(select(FeatureRecord).where(
            FeatureRecord.project_id == project_id,
            FeatureRecord.feature_version == "historical-v1",
            FeatureRecord.profile_name == selected_profile,
        )).all()
        commits = {commit.sha: commit for commit in self.session.scalars(
            select(CommitRecord).where(CommitRecord.project_id == project_id)
        ).all()}
        ordered = sorted((item for item in features if item.commit_sha in commits),
                         key=lambda item: (commits[item.commit_sha].authored_at, commits[item.commit_sha].id))
        defects = self.session.scalars(select(DefectRecord).where(
            DefectRecord.project_id == project_id,
            DefectRecord.source.in_(["manual", "confirmed"]),
        )).all()
        rows = []
        for item in ordered:
            commit = commits[item.commit_sha]
            payload = json.loads(item.features)
            values = payload.get("commit", {})
            prediction = self.predictor.predict(self._predictor_features(values))
            paths = {file.get("path") for file in payload.get("files", [])}
            label = self._future_label(commit, paths, defects, commits)
            rows.append({"commit_sha": commit.sha, "authored_at": commit.authored_at.isoformat(),
                         "prediction": prediction, "risk_band": self._band(prediction), "label": label,
                         "feature_record_id": item.id})

        labeled = [row for row in rows if row["label"] is not None]
        threshold = 60.0
        metrics = self._metrics(labeled, threshold)
        first = ordered[0] if ordered else None
        last = ordered[-1] if ordered else None
        profile = first.profile_name if first else selected_profile
        profile_hash = first.profile_configuration_hash if first else ""
        status = "insufficient_data" if len(labeled) < 2 else "ready"
        report = {
            "project_id": project_id,
            "configuration_hash": config_hash,
            "configuration": configuration,
            "predictor_version": PREDICTOR_VERSION,
            "profile_name": profile,
            "profile_configuration_hash": profile_hash,
            "status": status,
            "data_sufficiency": {"feature_records": len(rows), "labeled_samples": len(labeled),
                                  "minimum_labeled_samples": 2, "has_labels": bool(labeled)},
            "time_split": {"order": "authored_at_asc,id_asc", "start": first and commits[first.commit_sha].authored_at.isoformat(),
                           "end": last and commits[last.commit_sha].authored_at.isoformat(),
                           "evaluated_commits": len(rows)},
            "metrics": metrics,
            "baselines": self._baselines(labeled, threshold),
            "feature_lineage": {"feature_version": "historical-v1", "record_ids": [item.id for item in ordered],
                                "source": "persisted_feature_records"},
            "predictions": rows,
        }
        serialized = json.dumps(report, sort_keys=True, separators=(",", ":"))
        existing = self.session.scalar(select(EvaluationReportRecord).where(
            EvaluationReportRecord.project_id == project_id,
            EvaluationReportRecord.configuration_hash == config_hash,
            EvaluationReportRecord.predictor_version == PREDICTOR_VERSION,
            EvaluationReportRecord.profile_name == profile,
        ))
        now = datetime.now(timezone.utc)
        if existing is None:
            existing = EvaluationReportRecord(project_id=project_id, configuration_hash=config_hash,
                                              predictor_version=PREDICTOR_VERSION, profile_name=profile,
                                              profile_configuration_hash=profile_hash, report=serialized,
                                              created_at=now, updated_at=now)
            self.session.add(existing)
        else:
            existing.report = serialized
            existing.profile_name = profile
            existing.profile_configuration_hash = profile_hash
            existing.updated_at = now
        self.session.commit()
        return report

    def retrieve(self, project_id: str, configuration: dict[str, Any] | None = None,
                 profile_name: str | None = None) -> dict[str, Any]:
        configuration = configuration or {}
        config_hash = sha256(json.dumps(configuration, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        record = self.session.scalar(select(EvaluationReportRecord).where(
            EvaluationReportRecord.project_id == project_id,
            EvaluationReportRecord.configuration_hash == config_hash,
            EvaluationReportRecord.predictor_version == PREDICTOR_VERSION,
            EvaluationReportRecord.profile_name == (profile_name or "DEFAULT"),
        ))
        if record is None:
            raise ValueError(f"No evaluation report found for project_id={project_id}")
        return json.loads(record.report)

    def _predictor_features(self, values: dict[str, Any]) -> dict[str, float]:
        def value(name: str, default: float = 0.0) -> float:
            raw = values.get(name, {}).get("value", default) if isinstance(values.get(name), dict) else values.get(name, default)
            return float(raw if raw is not None else default)
        return {"files_touched": value("files_touched"), "churn": value("churn"),
                "complexity_delta": value("complexity_delta"), "external_proximity": value("external_dependency_proximity")}

    def _future_label(self, commit: CommitRecord, paths: set[str | None], defects: list[DefectRecord],
                      commits: dict[str, CommitRecord]) -> bool | None:
        if not defects:
            return None
        for defect in defects:
            defect_paths = {location.path for location in defect.locations}
            if not paths.intersection(defect_paths):
                continue
            if any(commits.get(link.commit_sha) and self._after(commits[link.commit_sha], commit)
                   for link in defect.fixing_commits):
                return True
        return False

    def _after(self, candidate: CommitRecord, current: CommitRecord) -> bool:
        return (candidate.authored_at, candidate.id) > (current.authored_at, current.id)

    def _metrics(self, rows: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
        if not rows:
            return {"sample_count": 0, "precision": None, "recall": None, "hit_rate": None,
                    "ordinal_mae": None, "calibration_status": "unavailable"}
        predicted = [row["prediction"] >= threshold for row in rows]
        actual = [row["label"] for row in rows]
        tp = sum(p and a for p, a in zip(predicted, actual))
        fp = sum(p and not a for p, a in zip(predicted, actual))
        fn = sum(not p and a for p, a in zip(predicted, actual))
        return {"sample_count": len(rows), "precision": round(tp / (tp + fp), 4) if tp + fp else 0.0,
                "recall": round(tp / (tp + fn), 4) if tp + fn else 0.0,
                "hit_rate": round(sum(p == a for p, a in zip(predicted, actual)) / len(rows), 4),
                "ordinal_mae": round(sum(abs((1 if a else 0) - (p / 100)) for p, a in zip([r["prediction"] for r in rows], actual)) / len(rows), 4)
                if len(rows) >= MIN_CALIBRATION_SAMPLE else None,
                "calibration_status": "available" if len(rows) >= MIN_CALIBRATION_SAMPLE else "insufficient_samples"}

    def _baselines(self, rows: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
        if not rows:
            return {"constant_median": {"sample_count": 0}, "constant_low": {"sample_count": 0}}
        median_label = median([row["prediction"] for row in rows]) >= threshold
        return {"constant_median": {"sample_count": len(rows), "hit_rate": round(sum(median_label == row["label"] for row in rows) / len(rows), 4)},
                "constant_low": {"sample_count": len(rows), "hit_rate": round(sum(not row["label"] for row in rows) / len(rows), 4)}}

    def _band(self, score: float) -> str:
        return "high" if score >= 60 else "medium" if score >= 25 else "low"
