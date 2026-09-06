"""Background execution for impact analyses that are too large to run inline
(QA Oracle Phase 1, Task 1.8).

No Celery / Redis in this project, so the queue is a thin ``threading`` wrapper
around a DB-backed job record. The job record *is* the
``branch_impact_analyses`` row: ``status`` moves ``pending -> running ->
completed | failed`` and, on success, ``payload`` holds the serialized
``ImpactAnalysis`` (so a finished job doubles as a warm cache entry).

The actual analysis is an injected ``runner(project_id, branch, baseline, depth)``
callable — wired to ``ImpactAnalysisService`` in Task 1.9. The API layer
(Task 1.10) decides *when* to go async via :func:`should_run_async`.
"""

from __future__ import annotations

import logging
import time
from collections import namedtuple
from datetime import datetime, timezone
from threading import Thread
from typing import Any, Callable

from app.models.qa_oracle import BranchImpactAnalysis
from app.services.bfs_traversal_engine_service import serialize_impact_analysis

logger = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_UNKNOWN = "unknown"

_TERMINAL = frozenset({STATUS_COMPLETED, STATUS_FAILED, STATUS_UNKNOWN})

#: Above this many estimated impact nodes the API should return 202 + poll URL.
ASYNC_NODE_THRESHOLD = 5000

JobStatus = namedtuple("JobStatus", ["id", "status", "result", "error_msg"])

Runner = Callable[[str, str, str, int], Any]


def should_run_async(estimated_nodes: int) -> bool:
    """True when a branch is large enough to warrant background processing."""
    return estimated_nodes > ASYNC_NODE_THRESHOLD


class AsyncJobQueue:
    """Submit / poll background impact-analysis jobs.

    Parameters
    ----------
    session_factory:
        A ``sessionmaker`` (not a live ``Session``) - each worker thread and each
        status read opens its own short-lived session.
    runner:
        ``(project_id, branch, baseline, depth) -> ImpactAnalysis | dict``. When
        ``None`` a submitted job fails with a clear error.
    poll_interval:
        Seconds between polls in :meth:`poll_job` (default 0.5).
    """

    def __init__(
        self,
        session_factory: Callable[[], Any],
        runner: Runner | None = None,
        *,
        poll_interval: float = 0.5,
    ) -> None:
        self._session_factory = session_factory
        self._runner = runner
        self._poll_interval = poll_interval
        self._threads: list[Thread] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def submit_job(
        self,
        job_type: str,
        project_id: str,
        branch: str,
        baseline: str,
        depth: int,
    ) -> str:
        with self._session_factory() as session:
            row = (
                session.query(BranchImpactAnalysis)
                .filter_by(project_id=project_id, branch=branch, baseline=baseline)
                .one_or_none()
            )
            if row is None:
                row = BranchImpactAnalysis(
                    project_id=project_id, branch=branch, baseline=baseline
                )
                session.add(row)
            row.status = STATUS_PENDING
            row.error_message = None
            row.payload = None
            session.commit()
            job_id = str(row.id)

        thread = Thread(
            target=self._run_job,
            args=(job_id, project_id, branch, baseline, depth),
            name=f"impact-job-{job_id}",
            daemon=True,
        )
        self._threads.append(thread)
        thread.start()
        return job_id

    def get_job_status(self, job_id: str) -> JobStatus:
        with self._session_factory() as session:
            row = session.get(BranchImpactAnalysis, int(job_id))
            if row is None:
                return JobStatus(job_id, STATUS_UNKNOWN, None, None)
            result = row.payload if row.status == STATUS_COMPLETED else None
            return JobStatus(job_id, row.status, result, row.error_message)

    def poll_job(self, job_id: str, timeout: int = 30) -> JobStatus:
        deadline = time.monotonic() + timeout
        while True:
            status = self.get_job_status(job_id)
            if status.status in _TERMINAL or time.monotonic() >= deadline:
                return status
            time.sleep(self._poll_interval)

    def wait_for_workers(self, timeout: float = 5.0) -> None:
        """Join spawned worker threads - for graceful shutdown and tests."""
        for thread in list(self._threads):
            thread.join(timeout)

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _run_job(
        self, job_id: str, project_id: str, branch: str, baseline: str, depth: int
    ) -> None:
        with self._session_factory() as session:
            row = session.get(BranchImpactAnalysis, int(job_id))
            if row is None:
                return
            row.status = STATUS_RUNNING
            session.commit()

        try:
            if self._runner is None:
                raise RuntimeError("AsyncJobQueue has no runner configured")
            payload = serialize_impact_analysis(
                self._runner(project_id, branch, baseline, depth)
            )
        except Exception as exc:  # noqa: BLE001 - recorded on the job row
            logger.exception("impact analysis job %s failed", job_id)
            self._finish(job_id, STATUS_FAILED, error=str(exc))
            return

        self._finish(job_id, STATUS_COMPLETED, payload=payload)

    def _finish(
        self,
        job_id: str,
        status: str,
        *,
        payload: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        with self._session_factory() as session:
            row = session.get(BranchImpactAnalysis, int(job_id))
            if row is None:
                return
            row.status = status
            if payload is not None:
                row.payload = payload
                row.computed_at = datetime.now(timezone.utc)
            if error is not None:
                row.error_message = error
            session.commit()


__all__ = [
    "AsyncJobQueue",
    "JobStatus",
    "should_run_async",
    "ASYNC_NODE_THRESHOLD",
    "STATUS_PENDING",
    "STATUS_RUNNING",
    "STATUS_COMPLETED",
    "STATUS_FAILED",
]
