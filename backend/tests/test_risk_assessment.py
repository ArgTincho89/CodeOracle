from __future__ import annotations

import subprocess
from pathlib import Path

from app.services.project_registry import ProjectRegistry


def test_risk_is_explicitly_cold_start(git_repository: Path) -> None:
    _write_commit(git_repository, "value = 1\n", "initial")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    registry.calculate_features(project["project_id"], sha)

    result = registry.calculate_risk(project["project_id"], sha)
    assert result["cold_start"] is True
    assert result["score_kind"] == "ordinal_baseline"
    assert "probability" not in str(result).lower()


def test_high_churn_and_confirmed_history_raise_regression_risk(git_repository: Path) -> None:
    source = git_repository / "module.py"
    _write_commit(git_repository, "value = 1\n", "initial")
    source.write_text("\n".join(f"value_{i} = {i}" for i in range(80)) + "\n", encoding="utf-8")
    _commit(git_repository, "large change")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    registry.calculate_features(project["project_id"], sha)
    registry.create_defect(project["project_id"], {
        "title": "Known regression", "source": "manual", "categories": ["regression"],
        "fixing_commits": [_git(git_repository, "rev-parse", "HEAD~1")],
        "affected_paths": ["module.py"],
    })

    result = registry.calculate_risk(project["project_id"], sha)
    assert result["dimensions"]["regression_risk"]["score"] >= 25
    assert result["dimensions"]["regression_risk"]["evidence"]


def test_incomplete_data_is_reported_and_repeat_is_deterministic(git_repository: Path) -> None:
    _write_commit(git_repository, "value = 1\n", "initial")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    registry.calculate_features(project["project_id"], sha)

    first = registry.calculate_risk(project["project_id"], sha)
    second = registry.calculate_risk(project["project_id"], sha)
    assert first == second
    assert first["confidence"] < 1
    assert first["dimensions"]["dependency_risk"]["category"] == "unavailable"


def test_risk_assessments_are_project_scoped(git_repository: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.name", "Test Author")
    _git(other, "config", "user.email", "test@example.com")
    _write_commit(git_repository, "one = 1\n", "one")
    _write_commit(other, "two = 2\n", "two")
    first_sha = _git(git_repository, "rev-parse", "HEAD")
    second_sha = _git(other, "rev-parse", "HEAD")
    registry = ProjectRegistry(tmp_path / "data")
    first = registry.register_project("one", str(git_repository))
    second = registry.register_project("two", str(other))
    registry.bootstrap_history(first["project_id"])
    registry.bootstrap_history(second["project_id"])
    registry.calculate_features(first["project_id"], first_sha)
    registry.calculate_features(second["project_id"], second_sha)
    registry.calculate_risk(first["project_id"], first_sha)

    try:
        registry.risk_status(second["project_id"], first_sha)
        assert False, "cross-project risk retrieval should fail"
    except ValueError:
        pass


def _write_commit(repository: Path, content: str, message: str) -> None:
    (repository / "module.py").write_text(content, encoding="utf-8")
    _commit(repository, message)


def _commit(repository: Path, message: str) -> None:
    subprocess.run(["git", "-C", str(repository), "add", "."], check=True, capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", message, "-q"], check=True, capture_output=True, text=True)


def _git(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True).stdout.strip()
