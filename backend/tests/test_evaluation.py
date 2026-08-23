from __future__ import annotations

import subprocess
from pathlib import Path

from app.services.project_registry import ProjectRegistry


def test_evaluation_is_time_ordered_and_future_labels_do_not_change_predictions(git_repository: Path) -> None:
    source = git_repository / "module.py"
    _write_commit(source, "value = 1\n", "initial")
    first_sha = _git(git_repository, "rev-parse", "HEAD")
    _write_commit(source, "value = 2\nvalue2 = 3\n", "change")
    second_sha = _git(git_repository, "rev-parse", "HEAD")
    _write_commit(source, "value = 3\n", "fix")
    fix_sha = _git(git_repository, "rev-parse", "HEAD")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    project_id = project["project_id"]
    registry.bootstrap_history(project_id)
    for sha in (first_sha, second_sha, fix_sha):
        registry.calculate_features(project_id, sha)

    before = registry.run_evaluation(project_id)
    registry.create_defect(project_id, {"title": "Known regression", "fixing_commits": [fix_sha], "affected_paths": ["module.py"]})
    after = registry.run_evaluation(project_id)

    assert [row["commit_sha"] for row in after["predictions"]] == [first_sha, second_sha, fix_sha]
    assert [row["prediction"] for row in before["predictions"]] == [row["prediction"] for row in after["predictions"]]
    assert [row["label"] for row in after["predictions"]] == [True, True, False]
    assert after["time_split"]["order"] == "authored_at_asc,id_asc"


def test_evaluation_reports_insufficient_data_and_repeat_is_deterministic(git_repository: Path) -> None:
    source = git_repository / "module.py"
    _write_commit(source, "value = 1\n", "initial")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry = ProjectRegistry(git_repository.parent / "data")
    project_id = registry.register_project(None, str(git_repository))["project_id"]
    registry.bootstrap_history(project_id)
    registry.calculate_features(project_id, sha)

    first = registry.run_evaluation(project_id)
    second = registry.run_evaluation(project_id)

    assert first == second
    assert first["status"] == "insufficient_data"
    assert first["metrics"]["calibration_status"] == "unavailable"


def test_evaluation_reports_are_project_scoped(git_repository: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.name", "Test Author")
    _git(other, "config", "user.email", "test@example.com")
    _write_commit(git_repository / "one.py", "one = 1\n", "one")
    _write_commit(other / "two.py", "two = 2\n", "two")
    registry = ProjectRegistry(tmp_path / "data")
    first_id = registry.register_project("one", str(git_repository))["project_id"]
    second_id = registry.register_project("two", str(other))["project_id"]
    registry.bootstrap_history(first_id)
    registry.bootstrap_history(second_id)
    first_sha = registry.stored_history(first_id)["history"][0]["sha"]
    registry.calculate_features(first_id, first_sha)
    registry.run_evaluation(first_id)

    try:
        registry.evaluation_status(second_id)
        assert False, "cross-project evaluation retrieval should fail"
    except ValueError:
        pass


def _write_commit(source: Path, content: str, message: str) -> None:
    source.write_text(content, encoding="utf-8")
    _git(source.parent, "add", ".")
    _git(source.parent, "commit", "-m", message, "-q")


def _git(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True).stdout.strip()
