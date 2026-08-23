from __future__ import annotations

import subprocess
from pathlib import Path

from sqlalchemy import func, select

from app.models.analysis import AnalysisArtifact, AnalysisFileRecord
from app.services.analysis_service import AnalysisService
from app.services.project_registry import ProjectRegistry


def test_analysis_is_idempotent_and_commit_specific(git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def first():\n    return 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    first_sha = _git_output(git_repository, "rev-parse", "HEAD")
    source.write_text("def second():\n    return 2\n", encoding="utf-8")
    _commit(git_repository, "second")
    second_sha = _git_output(git_repository, "rev-parse", "HEAD")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    first = registry.analyze_commit(project["project_id"], first_sha)
    repeated = registry.analyze_commit(project["project_id"], first_sha)
    second = registry.analyze_commit(project["project_id"], second_sha)

    assert first == repeated
    assert first["commit_sha"] == first_sha
    assert second["commit_sha"] == second_sha
    assert first["files"][0]["metrics"]["functions"] == ["first"]
    assert second["files"][0]["metrics"]["functions"] == ["second"]
    with registry.session_factory() as session:
        assert session.scalar(select(func.count(AnalysisArtifact.id))) == 2


def test_analysis_records_partial_parse_failure(git_repository: Path, monkeypatch) -> None:
    good = git_repository / "good.py"
    bad = git_repository / "bad.py"
    good.write_text("value = 1\n", encoding="utf-8")
    bad.write_text("value = 2\n", encoding="utf-8")
    _commit(git_repository, "files")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    original = AnalysisService.__init__

    def parser_init(service, session, parser=None):
        original(service, session, parser)
        real_parser = service.parser
        real_parse_file = real_parser.parse_file
        def parse_file(path):
            if Path(path).name == "bad.py":
                raise ValueError("synthetic parse failure")
            return real_parse_file(path)
        service.parser.parse_file = parse_file

    monkeypatch.setattr(AnalysisService, "__init__", parser_init)
    result = registry.analyze_commit(project["project_id"], _git_output(git_repository, "rev-parse", "HEAD"))

    assert result["status"] == "partial"
    assert result["completeness"] == "partial"
    assert {file["status"] for file in result["files"]} == {"parsed", "failed"}
    assert any(file.get("error") == "synthetic parse failure" for file in result["files"])
    with registry.session_factory() as session:
        assert session.scalar(select(func.count(AnalysisFileRecord.id))) == 2


def test_analysis_preserves_active_checkout(git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("committed = 1\n", encoding="utf-8")
    _commit(git_repository, "committed")
    commit_sha = _git_output(git_repository, "rev-parse", "HEAD")
    source.write_text("uncommitted = 2\n", encoding="utf-8")
    before_status = _git_output(git_repository, "status", "--porcelain")
    before_content = source.read_text(encoding="utf-8")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    registry.analyze_commit(project["project_id"], commit_sha)

    assert source.read_text(encoding="utf-8") == before_content
    assert _git_output(git_repository, "status", "--porcelain") == before_status


def _commit(repository: Path, message: str) -> None:
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", message, "-q"], check=True, capture_output=True, text=True)


def _git_output(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True).stdout.strip()
