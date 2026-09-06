from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.core.database import Base
from app.services.async_job_queue_service import (
    ASYNC_NODE_THRESHOLD,
    STATUS_COMPLETED,
    STATUS_FAILED,
    AsyncJobQueue,
    should_run_async,
)
from app.services.bfs_traversal_engine_service import (
    BFSTraversalEngine,
    deserialize_impact_analysis,
)


@pytest.fixture
def session_factory(tmp_path: Path):
    # NullPool + check_same_thread=False: each session (worker thread or main
    # thread) gets its own SQLite connection.
    engine = create_engine(
        f"sqlite:///{tmp_path / 'jobs.sqlite3'}",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autocommit=False, autoflush=False)
    engine.dispose()


def _analysis():
    return BFSTraversalEngine().compute_impact_closure(
        ["f0"], {"f0": ["f1"], "f1": ["f2"]}, depth_limit=5
    )


def test_should_run_async_threshold() -> None:
    assert should_run_async(ASYNC_NODE_THRESHOLD + 1) is True
    assert should_run_async(ASYNC_NODE_THRESHOLD) is False
    assert should_run_async(0) is False


def test_submit_returns_a_job_id(session_factory) -> None:
    queue = AsyncJobQueue(
        session_factory, runner=lambda *_: _analysis(), poll_interval=0.02
    )
    job_id = queue.submit_job("impact", "proj-1", "feature/x", "main", 5)
    assert job_id.isdigit()
    queue.wait_for_workers()


def test_poll_reaches_completed_with_result(session_factory) -> None:
    expected = _analysis()
    queue = AsyncJobQueue(
        session_factory, runner=lambda *_: expected, poll_interval=0.02
    )
    job_id = queue.submit_job("impact", "proj-1", "feature/x", "main", 5)

    status = queue.poll_job(job_id, timeout=5)

    assert status.status == STATUS_COMPLETED
    assert status.error_msg is None
    assert deserialize_impact_analysis(status.result) == expected
    queue.wait_for_workers()


def test_worker_error_marks_job_failed(session_factory) -> None:
    def boom(*_args):
        raise ValueError("bfs blew up")

    queue = AsyncJobQueue(session_factory, runner=boom, poll_interval=0.02)
    job_id = queue.submit_job("impact", "proj-1", "feature/x", "main", 5)

    status = queue.poll_job(job_id, timeout=5)

    assert status.status == STATUS_FAILED
    assert "bfs blew up" in status.error_msg
    assert status.result is None
    queue.wait_for_workers()


def test_missing_runner_fails_the_job(session_factory) -> None:
    queue = AsyncJobQueue(session_factory, runner=None, poll_interval=0.02)
    job_id = queue.submit_job("impact", "proj-1", "feature/x", "main", 5)
    status = queue.poll_job(job_id, timeout=5)
    assert status.status == STATUS_FAILED
    assert "runner" in status.error_msg
    queue.wait_for_workers()


def test_status_of_unknown_job(session_factory) -> None:
    queue = AsyncJobQueue(session_factory, runner=lambda *_: _analysis())
    status = queue.get_job_status("999999")
    assert status.status == "unknown"
    assert status.result is None
