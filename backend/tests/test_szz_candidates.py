from __future__ import annotations

import subprocess
from pathlib import Path

from app.models.defects import DefectCandidateRecord
from app.services.project_registry import ProjectRegistry


def test_szz_candidates_are_conservative_repeatable_and_project_scoped(tmp_path: Path, git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")
    _commit(git_repository, "introduce value")
    introducing = _git(git_repository, "rev-parse", "HEAD")
    source.write_text("value = 2\n", encoding="utf-8")
    _commit(git_repository, "change value")
    unrelated = _git(git_repository, "rev-parse", "HEAD")
    source.write_text("value = 3\n", encoding="utf-8")
    (git_repository / "notes.txt").write_text("fixed\n", encoding="utf-8")
    _commit(git_repository, "fix known bug")
    fixing = _git(git_repository, "rev-parse", "HEAD")

    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.name", "Test Author")
    _git(other, "config", "user.email", "test@example.com")
    (other / "other.py").write_text("value = 9\n", encoding="utf-8")
    _commit(other, "other")

    registry = ProjectRegistry(tmp_path / "data")
    project = registry.register_project("main", str(git_repository))
    other_project = registry.register_project("other", str(other))
    registry.bootstrap_history(project["project_id"])
    registry.bootstrap_history(other_project["project_id"])
    defect = registry.create_defect(project["project_id"], {"title": "wrong value", "fixing_commits": [fixing]})

    generated = registry.generate_defect_candidates(project["project_id"], defect["id"])
    assert len(generated["candidates"]) == 1
    candidate = generated["candidates"][0]
    assert candidate["introducing_commit_sha"] == unrelated
    assert candidate["status"] == "probable"
    assert candidate["confidence"] < 1
    assert candidate["algorithm_version"] == "szz-conservative-v1"
    assert any(item["reason"] == "unsupported_or_binary_file" for item in generated["diagnostics"])

    repeated = registry.generate_defect_candidates(project["project_id"], defect["id"])
    assert len(repeated["candidates"]) == 1
    assert registry.list_defect_candidates(other_project["project_id"]) == []
    with registry.session_factory() as session:
        assert session.query(DefectCandidateRecord).count() == 1
        assert session.query(DefectCandidateRecord).one().defect_id == defect["id"]
    assert introducing != unrelated


def test_szz_marks_multiple_blame_commits_ambiguous(git_repository: Path, tmp_path: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("first = 1\nsecond = 1\n", encoding="utf-8")
    _commit(git_repository, "base")
    source.write_text("first = 2\nsecond = 1\n", encoding="utf-8")
    _commit(git_repository, "change first")
    first_change = _git(git_repository, "rev-parse", "HEAD")
    source.write_text("first = 2\nsecond = 2\n", encoding="utf-8")
    _commit(git_repository, "change second")
    second_change = _git(git_repository, "rev-parse", "HEAD")
    source.write_text("first = 3\nsecond = 3\n", encoding="utf-8")
    _commit(git_repository, "fix both")
    fixing = _git(git_repository, "rev-parse", "HEAD")

    registry = ProjectRegistry(tmp_path / "data")
    project = registry.register_project("ambiguous", str(git_repository))
    registry.bootstrap_history(project["project_id"])
    defect = registry.create_defect(project["project_id"], {"title": "two changes", "fixing_commits": [fixing]})
    candidates = registry.generate_defect_candidates(project["project_id"], defect["id"])["candidates"]

    assert {item["introducing_commit_sha"] for item in candidates} == {first_change, second_change}
    assert all(item["status"] == "ambiguous" and item["confidence"] == 0.5 for item in candidates)


def _commit(repository: Path, message: str) -> None:
    _git(repository, "add", ".")
    _git(repository, "commit", "-m", message, "-q")


def _git(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True).stdout.strip()
