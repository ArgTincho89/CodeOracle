"""Phase 1 orchestrator: branch → changed symbols → transitive impact closure.

Coordinates the Phase 1 building blocks (GitDiffer, SymbolExtractor,
SymbolChangeDetector, BFSTraversalEngine, CacheManager, AsyncJobQueue,
PaginationEngine) behind a single :meth:`ImpactAnalysisService.analyze_impact`
call. The HTTP layer (Task 1.10) turns the returned dict into a 200 / 202 / 404 /
500 response.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.models.graph import GraphEdge, GraphSnapshot
from app.models.qa_oracle import BranchImpactAnalysis
from app.models.qa_oracle import ImpactNode as ImpactNodeRow
from app.models.qa_oracle import SymbolChange as SymbolChangeRow
from app.services.async_job_queue_service import AsyncJobQueue, should_run_async
from app.services.bfs_traversal_engine_service import ImpactAnalysis
from app.services.pagination_service import PaginationEngine

logger = logging.getLogger(__name__)

DEFAULT_DEPTH = 5
_GRAPH_READY_STATUSES = ("complete", "ok")


class ImpactAnalysisError(Exception):
    """Base error for the impact-analysis orchestrator (maps to HTTP 500)."""


class RefNotFoundError(ImpactAnalysisError):
    """A branch or baseline ref could not be resolved (maps to HTTP 404)."""


class ImpactAnalysisService:
    def __init__(
        self,
        session: Session,
        graph_builder: Any,
        *,
        git_differ: Any,
        symbol_extractor: Any,
        change_detector: Any,
        bfs_engine: Any,
        cache_manager: Any,
        async_queue: AsyncJobQueue | None = None,
        session_factory: Callable[[], Session] | None = None,
    ) -> None:
        self.session = session
        self.graph_builder = graph_builder
        self.git_differ = git_differ
        self.symbol_extractor = symbol_extractor
        self.change_detector = change_detector
        self.bfs_engine = bfs_engine
        self.cache_manager = cache_manager
        if async_queue is None and session_factory is not None:
            async_queue = AsyncJobQueue(session_factory, runner=self._run_headless)
        elif async_queue is not None and getattr(async_queue, "_runner", None) is None:
            # Close the loop: an externally-registered queue delegates back here.
            async_queue._runner = self._run_headless
        self.async_queue = async_queue

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def analyze_impact(
        self,
        project_id: str,
        branch: str,
        baseline: str = "main",
        depth: int = DEFAULT_DEPTH,
        page_size: int = 100,
        page: int = 1,
    ) -> dict[str, Any]:
        cached = self.cache_manager.get_cache(project_id, branch, baseline)
        if cached is not None:
            return self._response(
                project_id, branch, baseline, cached, page, page_size,
                status="completed", cached=True, symbol_changes=None,
            )

        analysis, symbol_changes = self._compute(project_id, branch, baseline, depth)

        total = analysis.statistics.get("impacted_symbols_total", 0)
        if self.async_queue is not None and should_run_async(total):
            job_id = self.async_queue.submit_job(
                "impact", project_id, branch, baseline, depth
            )
            return {
                "id": job_id,
                "status": "pending",
                "analysis": None,
                "changed_symbols": list(analysis.changed_symbols),
                "pagination": None,
                "polling_url": (
                    f"/api/v1/projects/{project_id}/impact-analysis/jobs/{job_id}"
                ),
            }

        self.cache_manager.set_cache(project_id, branch, baseline, analysis)
        self._persist_children(project_id, branch, baseline, analysis, symbol_changes)
        return self._response(
            project_id, branch, baseline, analysis, page, page_size,
            status="completed", cached=False, symbol_changes=symbol_changes,
        )

    # ------------------------------------------------------------------
    # Pipeline
    # ------------------------------------------------------------------

    def _run_headless(
        self, project_id: str, branch: str, baseline: str, depth: int
    ) -> ImpactAnalysis:
        analysis, _ = self._compute(project_id, branch, baseline, depth)
        return analysis

    def _compute(
        self, project_id: str, branch: str, baseline: str, depth: int
    ) -> tuple[ImpactAnalysis, list[tuple[Any, Any]]]:
        try:
            changed_files = self.git_differ.compute_aggregated_diff(
                project_id, branch, baseline
            )
        except ValueError as exc:
            raise RefNotFoundError(str(exc)) from exc
        except RuntimeError as exc:
            raise ImpactAnalysisError(f"git backend error: {exc}") from exc

        symbol_changes = self._collect_symbol_changes(project_id, changed_files)
        changed_ids = list(
            dict.fromkeys(
                f"function:{changed_file.filename}:{change.name}"
                for changed_file, change in symbol_changes
            )
        )
        call_edges = self._call_edges(project_id)
        analysis = self.bfs_engine.compute_impact_closure(changed_ids, call_edges, depth)
        return analysis, symbol_changes

    def _collect_symbol_changes(
        self, project_id: str, changed_files: list[Any]
    ) -> list[tuple[Any, Any]]:
        out: list[tuple[Any, Any]] = []
        for changed_file in changed_files:
            old_content = self.git_differ.read_blob(project_id, changed_file.old_sha) or ""
            new_content = self.git_differ.read_blob(project_id, changed_file.new_sha) or ""
            old_symbols = self.symbol_extractor.extract_symbols(
                old_content, filename=changed_file.filename
            )
            new_symbols = self.symbol_extractor.extract_symbols(
                new_content, filename=changed_file.filename
            )
            for change in self.change_detector.detect_changes(old_symbols, new_symbols):
                out.append((changed_file, change))
        return out

    def _call_edges(self, project_id: str) -> list[GraphEdge]:
        snapshot = (
            self.session.query(GraphSnapshot)
            .filter(
                GraphSnapshot.project_id == project_id,
                GraphSnapshot.status.in_(_GRAPH_READY_STATUSES),
            )
            .order_by(GraphSnapshot.updated_at.desc())
            .first()
        )
        if snapshot is None:
            logger.warning("no ready graph snapshot for project %s", project_id)
            return []
        return (
            self.session.query(GraphEdge)
            .filter_by(snapshot_id=snapshot.id, relation="calls")
            .all()
        )

    # ------------------------------------------------------------------
    # Persistence & response shaping
    # ------------------------------------------------------------------

    def _persist_children(
        self,
        project_id: str,
        branch: str,
        baseline: str,
        analysis: ImpactAnalysis,
        symbol_changes: list[tuple[Any, Any]],
    ) -> None:
        row = (
            self.session.query(BranchImpactAnalysis)
            .filter_by(project_id=project_id, branch=branch, baseline=baseline)
            .one()
        )
        self.session.query(ImpactNodeRow).filter_by(analysis_id=row.id).delete()
        self.session.query(SymbolChangeRow).filter_by(analysis_id=row.id).delete()

        for node in analysis.impacted_nodes:
            self.session.add(
                ImpactNodeRow(
                    analysis_id=row.id,
                    project_id=project_id,
                    source_symbol_name=node.source_symbol,
                    target_symbol_name=node.target_symbol,
                    target_file_path=_path_from_id(node.target_symbol),
                    distance=node.distance,
                    confidence=node.confidence,
                    call_frequency=(
                        str(node.call_frequency)
                        if node.call_frequency is not None
                        else None
                    ),
                )
            )
        for changed_file, change in symbol_changes:
            self.session.add(
                SymbolChangeRow(
                    analysis_id=row.id,
                    project_id=project_id,
                    branch=branch,
                    symbol_name=change.name,
                    file_path=changed_file.filename,
                    change_type=change.type,
                    old_signature=change.old_signature,
                    new_signature=change.new_signature,
                )
            )
        self.session.commit()

    def _response(
        self,
        project_id: str,
        branch: str,
        baseline: str,
        analysis: ImpactAnalysis,
        page: int,
        page_size: int,
        *,
        status: str,
        cached: bool,
        symbol_changes: list[tuple[Any, Any]] | None,
    ) -> dict[str, Any]:
        page_items, info = PaginationEngine.paginate(
            list(analysis.impacted_nodes), page, page_size
        )
        row = (
            self.session.query(BranchImpactAnalysis)
            .filter_by(project_id=project_id, branch=branch, baseline=baseline)
            .one_or_none()
        )
        if symbol_changes is None:
            changed_symbols: list[Any] = list(analysis.changed_symbols)
        else:
            changed_symbols = [
                {
                    "name": change.name,
                    "change_type": change.type,
                    "file_path": changed_file.filename,
                    "old_signature": change.old_signature,
                    "new_signature": change.new_signature,
                }
                for changed_file, change in symbol_changes
            ]
        return {
            "id": str(row.id) if row is not None else None,
            "status": status,
            "analysis": {
                "impacted_nodes": [dict(node._asdict()) for node in page_items],
                "statistics": dict(analysis.statistics),
                "cached": cached,
            },
            "changed_symbols": changed_symbols,
            "pagination": dict(info._asdict()),
            "polling_url": None,
        }


def _path_from_id(node_id: str) -> str | None:
    parts = node_id.split(":")
    return parts[1] if len(parts) >= 3 else None


__all__ = ["ImpactAnalysisService", "ImpactAnalysisError", "RefNotFoundError"]
