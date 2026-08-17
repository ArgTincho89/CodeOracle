from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import networkx as nx
from sqlalchemy import delete

from app.core.database import Base, SessionLocal, engine
from app.models.graph import CodeNode, GraphEdge, RepositoryRecord
from app.services.external_dependency_detector import ExternalDependencyDetector
from app.services.repository_indexer import RepositoryIndexer

Base.metadata.create_all(bind=engine)


class GraphBuilder:
    """Build a dependency graph from repository metadata and persist it to SQLite."""

    def sample_nodes(self) -> list[dict[str, str]]:
        return [
            {"id": "repo", "label": "Repository", "type": "system"},
            {"id": "api", "label": "Stripe API", "type": "external"},
            {"id": "payments", "label": "payments.py", "type": "file"},
            {"id": "checkout", "label": "checkout()", "type": "function"},
        ]

    def sample_edges(self) -> list[dict[str, str]]:
        return [
            {"source": "repo", "target": "payments", "type": "contains"},
            {"source": "payments", "target": "checkout", "type": "defines"},
            {"source": "checkout", "target": "api", "type": "calls"},
        ]

    def build(self, repo_path: str) -> dict[str, Any]:
        root = Path(repo_path)
        if not root.exists():
            return {"repo_path": repo_path, "status": "missing", "nodes": [], "edges": []}

        indexer = RepositoryIndexer()
        analyses = indexer.parser.parse_repository(root)
        detector = ExternalDependencyDetector()
        external_deps = detector.detect(root)
        graph = nx.DiGraph()
        graph.add_node("repo", type="system", label=root.name)

        with SessionLocal() as session:
            repo_record = session.query(RepositoryRecord).filter_by(path=str(root.resolve())).first()
            if repo_record is not None:
                session.execute(delete(GraphEdge).where(GraphEdge.repository_id == repo_record.id))
                session.execute(delete(CodeNode).where(CodeNode.repository_id == repo_record.id))
                session.delete(repo_record)
                session.commit()

            repo_record = RepositoryRecord(name=root.name, path=str(root.resolve()))
            session.add(repo_record)
            session.flush()

            for analysis in analyses:
                file_id = f"file:{analysis.path}"
                graph.add_node(file_id, type="file", label=Path(analysis.path).name, file_path=analysis.path)
                graph.add_edge("repo", file_id, relation="contains")

                session.add(
                    CodeNode(
                        repository_id=repo_record.id,
                        node_id=file_id,
                        node_type="file",
                        label=Path(analysis.path).name,
                        file_path=analysis.path,
                        is_external=False,
                        node_data={"language": analysis.language},
                    )
                )

                for class_name in analysis.classes:
                    class_id = f"class:{analysis.path}:{class_name}"
                    graph.add_node(class_id, type="class", label=class_name, file_path=analysis.path)
                    graph.add_edge(file_id, class_id, relation="defines")
                    session.add(
                        CodeNode(
                            repository_id=repo_record.id,
                            node_id=class_id,
                            node_type="class",
                            label=class_name,
                            file_path=analysis.path,
                            symbol_name=class_name,
                            is_external=False,
                            node_data={"language": analysis.language},
                        )
                    )

                for function_name in analysis.functions:
                    function_id = f"function:{analysis.path}:{function_name}"
                    graph.add_node(function_id, type="function", label=function_name, file_path=analysis.path)
                    graph.add_edge(file_id, function_id, relation="defines")
                    session.add(
                        CodeNode(
                            repository_id=repo_record.id,
                            node_id=function_id,
                            node_type="function",
                            label=function_name,
                            file_path=analysis.path,
                            symbol_name=function_name,
                            is_external=False,
                            node_data={"language": analysis.language},
                        )
                    )

                for import_line in analysis.imports:
                    import_name = self._extract_import_name(import_line)
                    if not import_name:
                        continue
                    external_id = f"external:{import_name}"
                    graph.add_node(external_id, type="external", label=import_name)
                    graph.add_edge(file_id, external_id, relation="imports")
                    session.add(
                        CodeNode(
                            repository_id=repo_record.id,
                            node_id=external_id,
                            node_type="external",
                            label=import_name,
                            file_path=analysis.path,
                            is_external=True,
                            node_data={"source_import": import_line},
                        )
                    )
            for dep in external_deps:
                external_id = f"external:{dep.name}:{dep.kind}"
                graph.add_node(external_id, type="external", label=dep.name, kind=dep.kind)
                graph.add_edge("repo", external_id, relation="depends_on")
                session.add(
                    CodeNode(
                        repository_id=repo_record.id,
                        node_id=external_id,
                        node_type="external",
                        label=dep.name,
                        file_path=dep.file_path,
                        is_external=True,
                        node_data={"kind": dep.kind, "evidence": dep.evidence, "line": dep.line},
                    )
                )
                session.add(
                    GraphEdge(
                        repository_id=repo_record.id,
                        source="repo",
                        target=external_id,
                        relation="depends_on",
                        edge_data={"kind": dep.kind, "file": dep.file_path, "line": dep.line},
                    )
                )

            for source, target, data in graph.edges(data=True):
                session.add(
                    GraphEdge(
                        repository_id=repo_record.id,
                        source=source,
                        target=target,
                        relation=data.get("relation", "depends_on"),
                        edge_data={"data": json.dumps(data, sort_keys=True)},
                    )
                )

            session.commit()

        nodes = [{"id": node_id, "label": data.get("label", node_id), "type": data.get("type", "unknown")} for node_id, data in graph.nodes(data=True)]
        edges = [{"source": source, "target": target, "type": data.get("relation", "depends_on")} for source, target, data in graph.edges(data=True)]
        return {"repo_path": str(root), "status": "ok", "nodes": nodes, "edges": edges, "external_dependencies": [
            {"name": dep.name, "kind": dep.kind, "file": dep.file_path, "line": dep.line}
            for dep in external_deps
        ]}

    def _extract_import_name(self, import_line: str) -> str | None:
        cleaned = import_line.strip()
        if not cleaned:
            return None
        if cleaned.startswith("import "):
            if " as " in cleaned:
                cleaned = cleaned.split(" as ", 1)[0]
            return cleaned.replace("import ", "").split(".", 1)[0].strip()
        if cleaned.startswith("from "):
            if " import " in cleaned:
                return cleaned.split(" import ", 1)[0].replace("from ", "").split(".", 1)[0].strip()
        return cleaned.split(" ", 1)[0].split(".", 1)[0].strip()
