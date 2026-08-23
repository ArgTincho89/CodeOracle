from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.analysis import AnalysisArtifact
from app.models.graph import CodeNode, GraphEdge, GraphSnapshot
from app.models.history import CommitRecord
from app.services.analysis_service import ANALYZER_VERSION
from app.services.graph_builder import GRAPH_ANALYZER_VERSION
from app.services.history_service import HistoryService


class HistoryApiService:
    """Read-only, project-scoped views over persisted history artifacts."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def commit_detail(self, project_id: str, commit_sha: str, file_limit: int = 200, file_offset: int = 0) -> dict[str, Any]:
        commit = self._commit(project_id, commit_sha)
        files = [HistoryService(self.session)._file_response(file) for file in commit.changed_files]
        files = files[file_offset:file_offset + file_limit]
        return {
            "project_id": project_id,
            "commit": {
                "sha": commit.sha,
                "author": commit.author,
                "date": commit.authored_at.isoformat(),
                "summary": commit.summary,
                "parents": [parent.parent_sha for parent in commit.parents],
                "files_changed": files,
            },
            "analysis": self._availability(AnalysisArtifact, project_id, commit_sha, ANALYZER_VERSION),
            "graph": self._availability(GraphSnapshot, project_id, commit_sha, GRAPH_ANALYZER_VERSION),
        }

    def compare(
        self, project_id: str, base_sha: str, target_sha: str, limit: int = 200, offset: int = 0
    ) -> dict[str, Any]:
        self._commit(project_id, base_sha)
        self._commit(project_id, target_sha)
        base = self._snapshot(project_id, base_sha)
        target = self._snapshot(project_id, target_sha)
        availability = {
            "base": self._snapshot_availability(base),
            "target": self._snapshot_availability(target),
        }
        if base is None or target is None:
            raise HistoryApiError("snapshot_unavailable", "Both commits need persisted graph snapshots.", availability, 409)
        if base.completeness != "complete" or target.completeness != "complete" or base.status not in {"complete", "ok"} or target.status not in {"complete", "ok"}:
            raise HistoryApiError("snapshot_incomplete", "Comparisons require complete graph snapshots.", availability, 409)

        base_nodes = {node.node_id: self._node_value(node) for node in base.nodes}
        target_nodes = {node.node_id: self._node_value(node) for node in target.nodes}
        base_edges = {self._edge_key(edge): self._edge_value(edge) for edge in base.edges}
        target_edges = {self._edge_key(edge): self._edge_value(edge) for edge in target.edges}
        files = self._diff(
            {key: value for key, value in base_nodes.items() if value["type"] == "file"},
            {key: value for key, value in target_nodes.items() if value["type"] == "file"},
            limit, offset,
        )
        nodes = self._diff(base_nodes, target_nodes, limit, offset)
        edges = self._diff(base_edges, target_edges, limit, offset)
        return {
            "project_id": project_id,
            "base_commit_sha": base_sha,
            "target_commit_sha": target_sha,
            "availability": availability,
            "completeness": "complete",
            "files": files[0],
            "nodes": nodes[0],
            "edges": edges[0],
            "truncated": files[1] or nodes[1] or edges[1],
        }

    def _commit(self, project_id: str, sha: str) -> CommitRecord:
        commit = self.session.scalar(select(CommitRecord).where(CommitRecord.project_id == project_id, CommitRecord.sha == sha))
        if commit is None:
            raise HistoryApiError("commit_not_found", f"Commit is not persisted for project_id={project_id}: {sha}", {}, 404)
        return commit

    def _snapshot(self, project_id: str, sha: str) -> GraphSnapshot | None:
        return self.session.scalar(select(GraphSnapshot).where(
            GraphSnapshot.project_id == project_id, GraphSnapshot.commit_sha == sha,
            GraphSnapshot.analyzer_version == GRAPH_ANALYZER_VERSION,
            GraphSnapshot.configuration_hash == self._configuration_hash(),
        ))

    def _availability(self, model, project_id: str, sha: str, version: str) -> dict[str, Any]:
        artifact = self.session.scalar(select(model).where(
            model.project_id == project_id, model.commit_sha == sha,
            model.analyzer_version == version, model.configuration_hash == self._configuration_hash(),
        ))
        return self._snapshot_availability(artifact)

    def _snapshot_availability(self, artifact) -> dict[str, Any]:
        return {"available": artifact is not None, "status": artifact.status if artifact else None, "completeness": artifact.completeness if artifact else None}

    def _configuration_hash(self) -> str:
        return hashlib.sha256(json.dumps({}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def _node_value(self, node: CodeNode) -> dict[str, Any]:
        return {"id": node.node_id, "label": node.label, "type": node.node_type, "file_path": node.file_path}

    def _edge_key(self, edge: GraphEdge) -> str:
        return f"{edge.source}\0{edge.target}\0{edge.relation}"

    def _edge_value(self, edge: GraphEdge) -> dict[str, Any]:
        return {"source": edge.source, "target": edge.target, "type": edge.relation}

    def _diff(self, base: dict[str, dict[str, Any]], target: dict[str, dict[str, Any]], limit: int, offset: int) -> tuple[dict[str, list[dict[str, Any]]], bool]:
        added = [target[key] for key in sorted(target.keys() - base.keys())]
        removed = [base[key] for key in sorted(base.keys() - target.keys())]
        changed = [target[key] for key in sorted(base.keys() & target.keys()) if base[key] != target[key]]
        all_items = added + removed + changed
        truncated = len(all_items) > limit
        selected = all_items[offset:offset + limit]
        # Slice each category by its position in the single bounded result set.
        selected_added = selected[: max(0, min(len(added) - offset, limit))] if offset < len(added) else []
        removed_offset = max(0, offset - len(added))
        removed_count = max(0, min(len(removed) - removed_offset, limit - len(selected_added)))
        selected_removed = removed[removed_offset:removed_offset + removed_count]
        changed_offset = max(0, offset - len(added) - len(removed))
        changed_count = max(0, limit - len(selected_added) - len(selected_removed))
        selected_changed = changed[changed_offset:changed_offset + changed_count]
        return ({"added": selected_added, "removed": selected_removed, "changed": selected_changed}, truncated or offset + limit < len(all_items))


class HistoryApiError(ValueError):
    def __init__(self, code: str, message: str, availability: dict[str, Any], status_code: int) -> None:
        super().__init__(message)
        self.code, self.message, self.availability, self.status_code = code, message, availability, status_code
