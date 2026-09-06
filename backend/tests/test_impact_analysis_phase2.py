from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.services.bfs_traversal_engine_service import BFSTraversalEngine
from app.services.cache_manager_service import CacheManager
from app.services.contract_change_classifier_service import ContractChangeClassifier
from app.services.deprecation_detector_service import DeprecationDetector
from app.services.external_api_change_detector_service import ExternalAPIChangeDetector
from app.services.git_differ_service import GitDifferService
from app.services.graph_builder import GraphBuilder
from app.services.impact_analysis_service import ImpactAnalysisService
from app.services.symbol_change_detector_service import SymbolChangeDetector
from app.services.symbol_extractor_service import SymbolExtractorService

PROJECT = "proj-2"


class _FakeRegistry:
    def __init__(self, project_id: str, repo_path: Path) -> None:
        self._projects = [{"project_id": project_id, "repo_path": str(repo_path)}]

    def list_projects(self):
        return self._projects


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(git_repository: Path) -> Path:
    module = git_repository / "mod.py"
    module.write_text(
        "import stripe\n\n"
        "def leaf():\n    return stripe.charge(amount=1)\n\n"
        "def middle():\n    return leaf()\n",
        encoding="utf-8",
    )
    _git(git_repository, "add", ".")
    _git(git_repository, "commit", "-q", "-m", "base")
    _git(git_repository, "branch", "-M", "main")
    _git(git_repository, "checkout", "-q", "-b", "feature")
    module.write_text(
        "import stripe\n\n"
        "def leaf(x):\n"                                    # breaking: required param added
        "    return stripe.charge(amount=1, currency='usd')\n\n"  # external params changed
        "def middle():\n    return leaf(1)\n\n"
        "# deprecated: use helper2 instead\n"
        "def helper():\n    return 0\n",
        encoding="utf-8",
    )
    _git(git_repository, "commit", "-aq", "-m", "phase 2 change")
    return git_repository


def test_phase1_plus_phase2_response(sqlite_session_factory, repo):
    GraphBuilder(session_factory=sqlite_session_factory).build(
        str(repo), PROJECT, _git(repo, "rev-parse", "feature")
    )

    with sqlite_session_factory() as session:
        service = ImpactAnalysisService(
            session,
            graph_builder=None,
            git_differ=GitDifferService(_FakeRegistry(PROJECT, repo)),
            symbol_extractor=SymbolExtractorService(),
            change_detector=SymbolChangeDetector(SymbolExtractorService()),
            bfs_engine=BFSTraversalEngine(),
            cache_manager=CacheManager(session),
            async_queue=None,
            contract_classifier=ContractChangeClassifier(),
            deprecation_detector=DeprecationDetector(),
            external_api_detector=ExternalAPIChangeDetector(),
        )

        result = service.analyze_impact(PROJECT, "feature", "main", depth=5)

        # contract: leaf() -> leaf(x) is breaking
        contract = {c["symbol"]: c for c in result["contract_analysis"]}
        assert contract["leaf"]["change_kind"] == "breaking"
        assert "x" in contract["leaf"]["details"]["params_required_added"]

        # deprecation: the "# deprecated: use helper2 instead" marker is found
        assert any(
            d["replacement"] == "helper2" for d in result["deprecation_info"]
        )

        # external API: stripe.charge gained a param
        assert any(
            c["service"] == "stripe" and c["change_type"] == "params_changed"
            for c in result["external_api_calls"]
        )
