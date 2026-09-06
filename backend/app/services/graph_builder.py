from __future__ import annotations

import hashlib
import json
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import networkx as nx
from sqlalchemy import select

from app.core.database import Base, SessionLocal, engine
from app.models.graph import CodeNode, GraphEdge, GraphSnapshot, RepositoryRecord
from app.services.external_dependency_detector import ExternalDependencyDetector
from app.services.repository_indexer import RepositoryIndexer
from app.parsers.tree_parser import LANGUAGE_BY_EXTENSION
from app.services.scanner_service import safe_extract_tar

Base.metadata.create_all(bind=engine)

GRAPH_ANALYZER_VERSION = "tree-sitter-graph-v1"


class GraphBuilder:
    """Build and persist immutable, commit-scoped dependency graph snapshots."""

    def __init__(self, session_factory=None) -> None:
        self.session_factory = session_factory or SessionLocal

    def build(
        self,
        repo_path: str,
        project_id: str | None = None,
        commit_sha: str | None = None,
        configuration: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        root = Path(repo_path).resolve()
        if not root.exists():
            return {"repo_path": repo_path, "status": "missing", "nodes": [], "edges": []}

        configuration = configuration or {}
        configuration_json = json.dumps(configuration, sort_keys=True, separators=(",", ":"))
        configuration_hash = hashlib.sha256(configuration_json.encode("utf-8")).hexdigest()
        project_id = project_id or f"path:{hashlib.sha256(str(root).encode()).hexdigest()}"
        commit_sha = commit_sha or self._head(root)
        source_root: Path = root
        temporary: tempfile.TemporaryDirectory[str] | None = None
        if commit_sha and self._is_git_repository(root):
            temporary = tempfile.TemporaryDirectory(prefix="codeoracle-graph-")
            archive_path = Path(temporary.name) / "snapshot.tar"
            source_root = Path(temporary.name) / "snapshot"
            source_root.mkdir()
            self._git(root, "archive", "--format=tar", "--output", str(archive_path), commit_sha)
            with tarfile.open(archive_path) as archive:
                safe_extract_tar(archive, source_root)

        now = datetime.now(timezone.utc)
        graph = nx.DiGraph()
        external_deps: list[Any] = []
        status = "complete"
        try:
            analyses, parse_partial = self._parse_repository(source_root)
            if parse_partial:
                status = "partial"
            external_deps = ExternalDependencyDetector().detect(source_root)
            graph.add_node("repo", type="system", label=source_root.name)

            with self.session_factory() as session:
                snapshot = session.scalar(
                    select(GraphSnapshot).where(
                        GraphSnapshot.project_id == project_id,
                        GraphSnapshot.commit_sha == commit_sha,
                        GraphSnapshot.analyzer_version == GRAPH_ANALYZER_VERSION,
                        GraphSnapshot.configuration_hash == configuration_hash,
                    )
                )
                if snapshot is None:
                    snapshot = GraphSnapshot(
                        project_id=project_id, commit_sha=commit_sha,
                        analyzer_version=GRAPH_ANALYZER_VERSION,
                        configuration_hash=configuration_hash, configuration=configuration_json,
                        status="running", completeness="none", created_at=now, updated_at=now,
                    )
                    session.add(snapshot)
                    session.flush()
                else:
                    session.query(CodeNode).filter_by(snapshot_id=snapshot.id).delete()
                    session.query(GraphEdge).filter_by(snapshot_id=snapshot.id).delete()
                    snapshot.status, snapshot.completeness = "running", "none"
                    snapshot.updated_at = now

                repository = session.scalar(select(RepositoryRecord).where(RepositoryRecord.path == str(root)))
                if repository is None:
                    repository = RepositoryRecord(name=root.name, path=str(root))
                    session.add(repository)
                    session.flush()
                snapshot.repository_id = repository.id
                self._add_node(session, snapshot, repository, graph, "repo", "system", source_root.name)

                for analysis in analyses:
                    analysis_path = Path(analysis.path).relative_to(source_root).as_posix()
                    file_id = f"file:{analysis_path}"
                    graph.add_node(file_id, type="file", label=Path(analysis_path).name, file_path=analysis_path)
                    graph.add_edge("repo", file_id, relation="contains")
                    self._add_node(session, snapshot, repository, graph, file_id, "file", Path(analysis_path).name,
                                   file_path=analysis_path, node_data={"language": analysis.language})
                    for kind, names in (("class", analysis.classes), ("function", analysis.functions)):
                        for name in names:
                            node_id = f"{kind}:{analysis_path}:{name}"
                            graph.add_node(node_id, type=kind, label=name, file_path=analysis_path)
                            graph.add_edge(file_id, node_id, relation="defines")
                            self._add_node(session, snapshot, repository, graph, node_id, kind, name,
                                           file_path=analysis_path, symbol_name=name,
                                           node_data={"language": analysis.language})
                    for import_line in analysis.imports:
                        import_name = self._extract_import_name(import_line)
                        if import_name:
                            external_id = f"external:{import_name}"
                            graph.add_node(external_id, type="external", label=import_name)
                            graph.add_edge(file_id, external_id, relation="imports")
                            self._add_node(session, snapshot, repository, graph, external_id, "external", import_name,
                                           file_path=analysis_path, is_external=True,
                                           node_data={"source_import": import_line})
                for dep in external_deps:
                    external_id = f"external:{dep.name}:{dep.kind}"
                    graph.add_node(external_id, type="external", label=dep.name, kind=dep.kind)
                    graph.add_edge("repo", external_id, relation="depends_on")
                    self._add_node(session, snapshot, repository, graph, external_id, "external", dep.name,
                                   file_path=dep.file_path, is_external=True,
                                   node_data={"kind": dep.kind, "evidence": dep.evidence, "line": dep.line})
                self._add_call_edges(graph, analyses, source_root)
                for source, target, data in graph.edges(data=True):
                    relation = data.get("relation", "depends_on")
                    edge_data: dict[str, Any] = {"data": json.dumps(data, sort_keys=True)}
                    if relation == "calls" and "call_count" in data:
                        edge_data["call_count"] = data["call_count"]
                    session.add(GraphEdge(snapshot_id=snapshot.id, repository_id=repository.id, source=source,
                                          target=target, relation=relation, edge_data=edge_data))
                snapshot.status, snapshot.completeness = ("ok" if commit_sha == "working-tree" else status), status
                snapshot.updated_at = datetime.now(timezone.utc)
                session.commit()
                result = self._response(snapshot, graph, root, source_root, external_deps)
        except Exception:
            with self.session_factory() as session:
                snapshot = session.scalar(select(GraphSnapshot).where(
                    GraphSnapshot.project_id == project_id, GraphSnapshot.commit_sha == commit_sha,
                    GraphSnapshot.analyzer_version == GRAPH_ANALYZER_VERSION,
                    GraphSnapshot.configuration_hash == configuration_hash,
                ))
                if snapshot is not None:
                    snapshot.status, snapshot.completeness = "failed", "none"
                    snapshot.updated_at = datetime.now(timezone.utc)
                    session.commit()
            raise
        finally:
            if temporary is not None:
                temporary.cleanup()
        return result

    def retrieve(self, project_id: str, commit_sha: str, configuration: dict[str, Any] | None = None,
                 node_limit: int = 500, node_offset: int = 0, edge_limit: int = 1000, edge_offset: int = 0) -> dict[str, Any]:
        configuration_json = json.dumps(configuration or {}, sort_keys=True, separators=(",", ":"))
        configuration_hash = hashlib.sha256(configuration_json.encode()).hexdigest()
        with self.session_factory() as session:
            snapshot = session.scalar(select(GraphSnapshot).where(
                GraphSnapshot.project_id == project_id, GraphSnapshot.commit_sha == commit_sha,
                GraphSnapshot.analyzer_version == GRAPH_ANALYZER_VERSION,
                GraphSnapshot.configuration_hash == configuration_hash,
            ))
            if snapshot is None:
                raise ValueError(f"No graph snapshot found for project_id={project_id}, commit_sha={commit_sha}")
            total_nodes = session.query(CodeNode).filter_by(snapshot_id=snapshot.id).count()
            total_edges = session.query(GraphEdge).filter_by(snapshot_id=snapshot.id).count()
            nodes = [{"id": n.node_id, "label": n.label, "type": n.node_type} for n in session.query(CodeNode).filter_by(snapshot_id=snapshot.id).order_by(CodeNode.id).offset(node_offset).limit(node_limit).all()]
            edges = [{"source": e.source, "target": e.target, "type": e.relation} for e in session.query(GraphEdge).filter_by(snapshot_id=snapshot.id).order_by(GraphEdge.id).offset(edge_offset).limit(edge_limit).all()]
            return self._metadata(snapshot, nodes, edges, {"nodes_total": total_nodes, "nodes_limit": node_limit, "nodes_offset": node_offset, "nodes_has_more": node_offset + len(nodes) < total_nodes, "edges_total": total_edges, "edges_limit": edge_limit, "edges_offset": edge_offset, "edges_has_more": edge_offset + len(edges) < total_edges})

    def retrieve_latest(self, project_id: str, configuration: dict[str, Any] | None = None,
                        node_limit: int = 500, node_offset: int = 0, edge_limit: int = 1000, edge_offset: int = 0) -> dict[str, Any]:
        configuration_json = json.dumps(configuration or {}, sort_keys=True, separators=(",", ":"))
        configuration_hash = hashlib.sha256(configuration_json.encode()).hexdigest()
        with self.session_factory() as session:
            snapshot = session.scalars(select(GraphSnapshot).where(
                GraphSnapshot.project_id == project_id,
                GraphSnapshot.analyzer_version == GRAPH_ANALYZER_VERSION,
                GraphSnapshot.configuration_hash == configuration_hash,
                GraphSnapshot.status.in_(["complete", "ok"]),
                GraphSnapshot.completeness == "complete",
            ).order_by(GraphSnapshot.updated_at.desc())).first()
            if snapshot is None:
                raise ValueError(f"No completed graph snapshot found for project_id={project_id}")
            return self.retrieve(project_id, snapshot.commit_sha, configuration, node_limit, node_offset, edge_limit, edge_offset)

    def _add_node(self, session, snapshot, repository, graph, node_id, node_type, label,
                   file_path=None, symbol_name=None, is_external=False, node_data=None):
        session.add(CodeNode(snapshot_id=snapshot.id, repository_id=repository.id, node_id=node_id,
                             node_type=node_type, label=label, file_path=file_path, symbol_name=symbol_name,
                             is_external=is_external, node_data=node_data or {}))

    def _add_call_edges(self, graph, analyses, source_root: Path) -> None:
        """Add best-effort function -> function ``calls`` edges (Task 1.5a).

        Callee resolution is conservative: same-file definition first, then a
        repo-wide *unique* function name; ambiguous or unresolved callees are
        skipped so the graph does not gain false edges.
        """
        name_index: dict[str, list[str]] = {}
        per_file: list[tuple[str, set[str], list[tuple[str, str]]]] = []
        for analysis in analyses:
            rel = Path(analysis.path).relative_to(source_root).as_posix()
            local = set(analysis.functions)
            for function_name in local:
                name_index.setdefault(function_name, []).append(f"function:{rel}:{function_name}")
            per_file.append((rel, local, list(getattr(analysis, "calls", []))))

        for rel, local, calls in per_file:
            counts: dict[tuple[str, str], int] = {}
            for caller, callee in calls:
                if caller not in local:
                    continue
                caller_id = f"function:{rel}:{caller}"
                if callee in local:
                    callee_id = f"function:{rel}:{callee}"
                else:
                    candidates = name_index.get(callee, [])
                    if len(candidates) != 1:
                        continue
                    callee_id = candidates[0]
                if caller_id == callee_id:
                    continue
                if not (graph.has_node(caller_id) and graph.has_node(callee_id)):
                    continue
                counts[(caller_id, callee_id)] = counts.get((caller_id, callee_id), 0) + 1
            for (caller_id, callee_id), count in counts.items():
                graph.add_edge(caller_id, callee_id, relation="calls", call_count=count)

    def _parse_repository(self, root: Path):
        parser = RepositoryIndexer().parser
        analyses = []
        partial = False
        for candidate in sorted(root.rglob("*")):
            if not candidate.is_file() or candidate.suffix.lower() not in LANGUAGE_BY_EXTENSION:
                continue
            try:
                analysis = parser.parse_file(candidate)
            except Exception:
                partial = True
                continue
            if analysis is not None:
                analyses.append(analysis)
        return analyses, partial

    def _response(self, snapshot, graph, root, source_root, external_deps):
        all_nodes = [{"id": node_id, "label": data.get("label", node_id), "type": data.get("type", "unknown")}
                 for node_id, data in graph.nodes(data=True)]
        all_edges = [{"source": source, "target": target, "type": data.get("relation", "depends_on")}
                 for source, target, data in graph.edges(data=True)]
        node_limit, edge_limit = 500, 1000
        nodes, edges = all_nodes[:node_limit], all_edges[:edge_limit]
        response = self._metadata(snapshot, nodes, edges, {
            "nodes_total": len(all_nodes), "nodes_limit": node_limit, "nodes_offset": 0,
            "nodes_has_more": len(all_nodes) > node_limit, "edges_total": len(all_edges),
            "edges_limit": edge_limit, "edges_offset": 0, "edges_has_more": len(all_edges) > edge_limit,
        })
        response.update({"repo_path": str(root), "external_dependencies": [
            {"name": dep.name, "kind": dep.kind, "file": self._relative_dependency_path(dep.file_path, source_root), "line": dep.line}
            for dep in external_deps
        ]})
        return response

    def _relative_dependency_path(self, path: str | None, source_root: Path) -> str | None:
        if path is None:
            return None
        try:
            return Path(path).relative_to(source_root).as_posix()
        except ValueError:
            return path.replace("\\", "/")

    def _metadata(self, snapshot, nodes, edges, limits=None):
        return {"project_id": snapshot.project_id, "commit_sha": snapshot.commit_sha,
                "analyzer_version": snapshot.analyzer_version, "configuration": json.loads(snapshot.configuration),
                "status": snapshot.status, "completeness": snapshot.completeness,
                 "nodes": nodes, "edges": edges, **(limits or {})}

    def _head(self, root):
        try:
            return self._git(root, "rev-parse", "HEAD").stdout.strip()
        except (subprocess.CalledProcessError, FileNotFoundError):
            return "working-tree"

    def _is_git_repository(self, root):
        return (root / ".git").exists()

    def _git(self, root: Path, *args: str):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)

    def _extract_import_name(self, import_line: str) -> str | None:
        cleaned = import_line.strip()
        if not cleaned:
            return None
        if cleaned.startswith("import "):
            if " as " in cleaned:
                cleaned = cleaned.split(" as ", 1)[0]
            return cleaned.replace("import ", "").split(".", 1)[0].strip()
        if cleaned.startswith("from ") and " import " in cleaned:
            return cleaned.split(" import ", 1)[0].replace("from ", "").split(".", 1)[0].strip()
        return cleaned.split(" ", 1)[0].split(".", 1)[0].strip()
