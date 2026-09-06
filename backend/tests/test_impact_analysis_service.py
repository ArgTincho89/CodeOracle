from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.models.qa_oracle import BranchImpactAnalysis, ImpactNode, SymbolChange
from app.services.bfs_traversal_engine_service import BFSTraversalEngine
from app.services.cache_manager_service import CacheManager
from app.services.git_differ_service import GitDifferService
from app.services.graph_builder import GraphBuilder
from app.services.impact_analysis_service import (
    ImpactAnalysisService,
    RefNotFoundError,
)
from app.services.symbol_change_detector_service import SymbolChangeDetector
from app.services.symbol_extractor_service import SymbolExtractorService

PROJECT = "proj-1"


class _FakeRegistry:
    def __init__(self, project_id: str, repo_path: Path) -> None:
        self._projects = [{"project_id": project_id, "repo_path": str(repo_path)}]

    def list_projects(self):
        return self._projects


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _build_service(session, repo: Path) -> ImpactAnalysisService:
    registry = _FakeRegistry(PROJECT, repo)
    return ImpactAnalysisService(
        session,
        graph_builder=None,
        git_differ=GitDifferService(registry),
        symbol_extractor=SymbolExtractorService(),
        change_detector=SymbolChangeDetector(SymbolExtractorService()),
        bfs_engine=BFSTraversalEngine(),
        cache_manager=CacheManager(session),
        async_queue=None,
    )


@pytest.fixture
def repo_with_signature_change(git_repository: Path) -> Path:
    module = git_repository / "mod.py"
    module.write_text(
        "def leaf():\n    return 1\n\n"
        "def middle():\n    return leaf()\n\n"
        "def top():\n    return middle()\n",
        encoding="utf-8",
    )
    _git(git_repository, "add", ".")
    _git(git_repository, "commit", "-q", "-m", "base")
    _git(git_repository, "branch", "-M", "main")
    _git(git_repository, "checkout", "-q", "-b", "feature")
    module.write_text(
        "def leaf(x):\n    return x\n\n"          # signature change: leaf() -> leaf(x)
        "def middle():\n    return leaf(1)\n\n"
        "def top():\n    return middle()\n",
        encoding="utf-8",
    )
    _git(git_repository, "commit", "-aq", "-m", "change leaf signature")
    return git_repository


def test_analyze_impact_end_to_end(sqlite_session_factory, repo_with_signature_change):
    repo = repo_with_signature_change
    feature_sha = _git(repo, "rev-parse", "feature")
    GraphBuilder(session_factory=sqlite_session_factory).build(str(repo), PROJECT, feature_sha)

    with sqlite_session_factory() as session:
        service = _build_service(session, repo)

        result = service.analyze_impact(PROJECT, "feature", "main", depth=5)

        assert result["status"] == "completed"
        assert result["analysis"]["cached"] is False

        changed = {c["name"]: c["change_type"] for c in result["changed_symbols"]}
        assert changed == {"leaf": "modified"}

        impacted = {
            n["target_symbol"]: n["distance"]
            for n in result["analysis"]["impacted_nodes"]
        }
        assert impacted == {
            "function:mod.py:middle": 1,
            "function:mod.py:top": 2,
        }
        assert result["pagination"]["total"] == 2

        # persistence
        row = session.query(BranchImpactAnalysis).filter_by(
            project_id=PROJECT, branch="feature", baseline="main"
        ).one()
        assert row.status == "completed"
        assert session.query(ImpactNode).filter_by(analysis_id=row.id).count() == 2
        assert session.query(SymbolChange).filter_by(analysis_id=row.id).count() == 1

        # second call is served from cache
        again = service.analyze_impact(PROJECT, "feature", "main", depth=5)
        assert again["analysis"]["cached"] is True
        assert {
            n["target_symbol"] for n in again["analysis"]["impacted_nodes"]
        } == {"function:mod.py:middle", "function:mod.py:top"}


def test_unknown_branch_raises_ref_not_found(sqlite_session_factory, repo_with_signature_change):
    with sqlite_session_factory() as session:
        service = _build_service(session, repo_with_signature_change)
        with pytest.raises(RefNotFoundError):
            service.analyze_impact(PROJECT, "does-not-exist", "main")


def test_cache_hit_short_circuits_the_pipeline(sqlite_session_factory):
    from app.services.bfs_traversal_engine_service import ImpactAnalysis, ImpactNode as BfsNode

    cached = ImpactAnalysis(
        changed_symbols=["function:a.py:f"],
        impacted_nodes=[BfsNode("function:a.py:f", "function:a.py:g", 1, 0.85, None)],
        statistics={"impacted_symbols_total": 1},
    )

    class _Boom:
        def __getattr__(self, _name):
            raise AssertionError("pipeline should not run on a cache hit")

    class _Cache:
        def get_cache(self, *_a):
            return cached

    with sqlite_session_factory() as session:
        service = ImpactAnalysisService(
            session,
            graph_builder=None,
            git_differ=_Boom(),
            symbol_extractor=_Boom(),
            change_detector=_Boom(),
            bfs_engine=_Boom(),
            cache_manager=_Cache(),
            async_queue=None,
        )
        result = service.analyze_impact("p", "b", "main")

    assert result["status"] == "completed"
    assert result["analysis"]["cached"] is True
    assert result["analysis"]["impacted_nodes"][0]["target_symbol"] == "function:a.py:g"
