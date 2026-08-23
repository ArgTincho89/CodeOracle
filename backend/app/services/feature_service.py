from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.analysis import AnalysisArtifact, AnalysisFileRecord
from app.models.features import FeatureRecord
from app.models.graph import GraphEdge, GraphSnapshot
from app.models.history import ChangedFileRecord, CommitRecord
from app.services.analysis_service import ANALYZER_VERSION
from app.services.graph_builder import GRAPH_ANALYZER_VERSION
from app.services.profile_service import DEFAULT_PROFILE, configuration_hash

FEATURE_VERSION = "historical-v1"


class DefectSource(Protocol):
    def prior_known_defects(self, project_id: str, commit_sha: str, path: str | None) -> int | None: ...


class NoDefectSource:
    def prior_known_defects(self, project_id: str, commit_sha: str, path: str | None) -> int | None:
        return None


class HistoricalFeatureService:
    """Extract deterministic features from persisted history and analysis inputs."""

    def __init__(self, session: Session, defect_source: DefectSource | None = None) -> None:
        self.session = session
        self.defect_source = defect_source or NoDefectSource()

    def calculate(self, project_id: str, commit_sha: str, profile: dict[str, Any] | None = None) -> dict[str, Any]:
        profile = profile or {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
        existing = self.session.scalar(select(FeatureRecord).where(
            FeatureRecord.project_id == project_id,
            FeatureRecord.commit_sha == commit_sha,
            FeatureRecord.feature_version == FEATURE_VERSION,
            FeatureRecord.profile_name == profile.get("name", "DEFAULT"),
            FeatureRecord.profile_configuration_hash == profile.get("configuration_hash", ""),
        ))
        if existing is not None:
            return self._response(existing)

        commit = self.session.scalar(select(CommitRecord).where(
            CommitRecord.project_id == project_id, CommitRecord.sha == commit_sha,
        ))
        if commit is None:
            raise ValueError(f"Commit is not persisted for project_id={project_id}: {commit_sha}")

        analysis = self.session.scalar(select(AnalysisArtifact).where(
            AnalysisArtifact.project_id == project_id, AnalysisArtifact.commit_sha == commit_sha,
            AnalysisArtifact.analyzer_version == ANALYZER_VERSION,
            AnalysisArtifact.profile_name == profile.get("name", "DEFAULT"),
            AnalysisArtifact.profile_configuration_hash == profile.get("configuration_hash", ""),
        ).order_by(AnalysisArtifact.id.desc()))
        graph = self.session.scalar(select(GraphSnapshot).where(
            GraphSnapshot.project_id == project_id, GraphSnapshot.commit_sha == commit_sha,
            GraphSnapshot.analyzer_version == GRAPH_ANALYZER_VERSION,
        ).order_by(GraphSnapshot.id.desc()))
        parent_sha = commit.parents[0].parent_sha if commit.parents else None
        parent = self._commit(project_id, parent_sha) if parent_sha else None
        current_files = list(commit.changed_files)
        analysis_by_path = {item.path: item for item in analysis.files} if analysis else {}
        graph_metrics = self._graph_metrics(graph)

        file_features = [self._file_features(project_id, commit_sha, file, parent, analysis_by_path, graph_metrics)
                         for file in sorted(current_files, key=lambda item: (item.new_path or item.old_path or ""))]
        commit_features = self._commit_features(project_id, commit_sha, current_files, file_features, analysis)
        payload = {"commit": commit_features, "files": file_features}
        lineage = {
            "feature_version": FEATURE_VERSION,
            "inputs": {
                "commit": commit.id,
                "changed_files": [file.id for file in current_files],
                "parent_commit": parent.id if parent else None,
                "analysis_artifact": analysis.id if analysis else None,
                "graph_snapshot": graph.id if graph else None,
                "defect_source": type(self.defect_source).__name__,
            },
            "analyzer_versions": {
                "analysis": analysis.analyzer_version if analysis else None,
                "graph": graph.analyzer_version if graph else None,
            },
            "configuration_hashes": {
                "analysis": analysis.configuration_hash if analysis else None,
                "graph": graph.configuration_hash if graph else None,
            },
            "profile": {
                "name": profile.get("name", "DEFAULT"),
                "configuration_hash": profile.get("configuration_hash", ""),
                "configuration_version": profile.get("configuration_version", 1),
            },
        }
        now = datetime.now(timezone.utc)
        record = FeatureRecord(project_id=project_id, commit_sha=commit_sha, feature_version=FEATURE_VERSION,
                               features=json.dumps(payload, sort_keys=True, separators=(",", ":")),
                               lineage=json.dumps(lineage, sort_keys=True, separators=(",", ":")),
                               created_at=now, updated_at=now)
        if analysis:
            record.profile_id = analysis.profile_id
            record.profile_name = analysis.profile_name
            record.profile_configuration_hash = analysis.profile_configuration_hash
            record.profile_configuration_version = analysis.profile_configuration_version
        else:
            selected = profile
            record.profile_id = selected.get("id")
            record.profile_name = selected["name"]
            record.profile_configuration_hash = selected["configuration_hash"]
            record.profile_configuration_version = selected.get("configuration_version", 1)
        self.session.add(record)
        self.session.commit()
        return self._response(record)

    def retrieve(self, project_id: str, commit_sha: str, profile: dict[str, Any] | None = None) -> dict[str, Any]:
        profile = profile or {**DEFAULT_PROFILE, "configuration_hash": configuration_hash(DEFAULT_PROFILE)}
        record = self.session.scalar(select(FeatureRecord).where(
            FeatureRecord.project_id == project_id, FeatureRecord.commit_sha == commit_sha,
            FeatureRecord.feature_version == FEATURE_VERSION,
            FeatureRecord.profile_name == profile.get("name", "DEFAULT"),
            FeatureRecord.profile_configuration_hash == profile.get("configuration_hash", ""),
        ))
        if record is None:
            raise ValueError(f"No feature record found for project_id={project_id}, commit_sha={commit_sha}")
        return self._response(record)

    def _commit(self, project_id: str, sha: str | None) -> CommitRecord | None:
        if not sha:
            return None
        return self.session.scalar(select(CommitRecord).where(
            CommitRecord.project_id == project_id, CommitRecord.sha == sha,
        ))

    def _file_features(self, project_id: str, commit_sha: str, file: ChangedFileRecord,
                       parent: CommitRecord | None, analysis_by_path: dict[str, AnalysisFileRecord],
                       graph_metrics: dict[str, dict[str, Any]]) -> dict[str, Any]:
        path = file.new_path or file.old_path
        previous = self._previous_file(project_id, parent, file.old_path or path)
        current_analysis = analysis_by_path.get(path or "")
        complexity = self._json_metric(current_analysis, "complexity")
        previous_analysis = self._analysis_file(project_id, parent.sha if parent else None, file.old_path or path)
        old_complexity = self._json_metric(previous_analysis, "complexity")
        complexity_delta = (complexity - old_complexity) if complexity is not None and old_complexity is not None else None
        parse_available = current_analysis is not None
        path_graph = graph_metrics.get(path or "")
        return {"path": path, "old_path": file.old_path, "new_path": file.new_path, "status": file.status,
                "features": {
                    "additions": self._metric(file.additions, "binary_or_missing_stat" if file.additions is None else None),
                    "deletions": self._metric(file.deletions, "binary_or_missing_stat" if file.deletions is None else None),
                    "churn": self._metric(file.additions + file.deletions if file.additions is not None and file.deletions is not None else None,
                                           "binary_or_missing_stat" if file.additions is None or file.deletions is None else None),
                    "change_frequency": self._metric(self._change_frequency(project_id, commit_sha, path)),
                    "complexity_delta": self._metric(complexity_delta, "analysis_missing_or_no_parent" if complexity_delta is None else None),
                    "dependency_fan_in": self._metric(path_graph["fan_in"] if path_graph else None, "graph_snapshot_missing" if path_graph is None else None),
                    "dependency_fan_out": self._metric(path_graph["fan_out"] if path_graph else None, "graph_snapshot_missing" if path_graph is None else None),
                    "external_dependency_proximity": self._metric(path_graph["external_proximity"] if path_graph else None,
                                                                    "graph_snapshot_missing" if path_graph is None else None),
                    "parse_confidence": self._metric(1.0 if current_analysis and current_analysis.status == "parsed" else None,
                                                      "analysis_missing_or_file_failed" if not parse_available or current_analysis.status != "parsed" else None),
                    "parse_completeness": self._metric(current_analysis.artifact.completeness if current_analysis else None,
                                                        "analysis_missing" if current_analysis is None else None),
                    "prior_known_defect_count": self._defect_metric(project_id, commit_sha, path),
                },
                "analysis": {"status": current_analysis.status if current_analysis else None,
                             "completeness": "available" if current_analysis else "unavailable"}}

    def _commit_features(self, project_id: str, commit_sha: str, files: list[ChangedFileRecord],
                         file_features: list[dict[str, Any]], analysis: AnalysisArtifact | None) -> dict[str, Any]:
        def total(name: str) -> int | None:
            values = [file["features"][name]["value"] for file in file_features]
            return sum(values) if values and all(value is not None for value in values) else None
        return {"files_touched": self._metric(len(files)),
                "additions": self._metric(total("additions"), "one_or_more_stats_missing" if total("additions") is None else None),
                "deletions": self._metric(total("deletions"), "one_or_more_stats_missing" if total("deletions") is None else None),
                "churn": self._metric(total("churn"), "one_or_more_stats_missing" if total("churn") is None else None),
                "complexity_delta": self._aggregate(file_features, "complexity_delta", "no_defensible_file_deltas"),
                "parse_confidence": self._metric(sum(1 for item in file_features if item["features"]["parse_confidence"]["available"]) / len(file_features)
                                                  if file_features and analysis else None,
                                                  "analysis_missing" if analysis is None else None),
                "parse_completeness": self._metric(analysis.completeness if analysis else None,
                                                    "analysis_missing" if analysis is None else None),
                "external_dependency_proximity": self._aggregate(file_features, "external_dependency_proximity", "graph_snapshot_missing")}

    def _aggregate(self, files: list[dict[str, Any]], name: str, reason: str) -> dict[str, Any]:
        values = [item["features"][name]["value"] for item in files if item["features"][name]["value"] is not None]
        return self._metric(sum(values) / len(values) if values and len(values) == len(files) else None,
                            None if values and len(values) == len(files) else reason)

    def _graph_metrics(self, snapshot: GraphSnapshot | None) -> dict[str, dict[str, Any]]:
        if snapshot is None or snapshot.completeness != "complete" or snapshot.status not in {"complete", "ok"}:
            return {}
        paths = {node.node_id: node.file_path for node in snapshot.nodes if node.node_type == "file" and node.file_path}
        result = {path: {"fan_in": 0, "fan_out": 0, "external_proximity": 0} for path in paths.values()}
        node_paths = {node_id: path for node_id, path in paths.items()}
        for node_id, path in paths.items():
            node_paths[node_id] = path
        dependency_relations = {"imports", "depends_on", "calls", "uses", "references"}
        for edge in snapshot.edges:
            if edge.relation not in dependency_relations:
                continue
            source_path = node_paths.get(edge.source)
            target_path = node_paths.get(edge.target)
            if source_path in result:
                result[source_path]["fan_out"] += 1
                if edge.target.startswith("external:"):
                    result[source_path]["external_proximity"] += 1
            if target_path in result:
                result[target_path]["fan_in"] += 1
        for metrics in result.values():
            metrics["external_proximity"] /= metrics["fan_out"] or 1
        return result

    def _previous_file(self, project_id: str, parent: CommitRecord | None, path: str | None) -> ChangedFileRecord | None:
        if not parent or not path:
            return None
        return next((file for file in parent.changed_files if path in {file.old_path, file.new_path}), None)

    def _change_frequency(self, project_id: str, commit_sha: str, path: str | None) -> int:
        if not path:
            return 0
        return self.session.scalar(select(func.count(ChangedFileRecord.id)).join(CommitRecord).where(
            CommitRecord.project_id == project_id, CommitRecord.sha != commit_sha,
            (ChangedFileRecord.old_path == path) | (ChangedFileRecord.new_path == path),
        )) or 0

    def _analysis_file(self, project_id: str, commit_sha: str | None, path: str | None) -> AnalysisFileRecord | None:
        if not commit_sha or not path:
            return None
        artifact = self.session.scalar(select(AnalysisArtifact).where(
            AnalysisArtifact.project_id == project_id, AnalysisArtifact.commit_sha == commit_sha,
            AnalysisArtifact.analyzer_version == ANALYZER_VERSION,
        ).order_by(AnalysisArtifact.id.desc()))
        return next((file for file in artifact.files if file.path == path), None) if artifact else None

    def _json_metric(self, record: AnalysisFileRecord | None, name: str) -> int | float | None:
        if not record or not record.metrics:
            return None
        return json.loads(record.metrics).get(name)

    def _defect_metric(self, project_id: str, commit_sha: str, path: str | None) -> dict[str, Any]:
        value = self.defect_source.prior_known_defects(project_id, commit_sha, path)
        return self._metric(value, "defect_source_unavailable" if value is None else None)

    def _metric(self, value: Any, reason: str | None = None) -> dict[str, Any]:
        return {"value": value, "available": value is not None, **({"reason": reason} if value is None and reason else {})}

    def _response(self, record: FeatureRecord) -> dict[str, Any]:
        return {"project_id": record.project_id, "commit_sha": record.commit_sha,
                "feature_version": record.feature_version, "profile_name": record.profile_name,
                "profile_configuration_hash": record.profile_configuration_hash,
                "profile_configuration_version": record.profile_configuration_version,
                "features": json.loads(record.features),
                "lineage": json.loads(record.lineage)}
