from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.services.project_registry import ProjectRegistry


def test_feature_extraction_is_deterministic_and_reuses_record(git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def first():\n    return 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    first_sha = _git(git_repository, "rev-parse", "HEAD")
    source.write_text("def first():\n    if True:\n        return 2\n", encoding="utf-8")
    _commit(git_repository, "second")
    second_sha = _git(git_repository, "rev-parse", "HEAD")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    registry.analyze_commit(project["project_id"], first_sha)
    registry.analyze_commit(project["project_id"], second_sha)

    first = registry.calculate_features(project["project_id"], second_sha)
    repeated = registry.calculate_features(project["project_id"], second_sha)

    assert first == repeated
    assert first["feature_version"] == "historical-v1"
    assert first["features"]["commit"]["churn"]["value"] == 3
    assert first["features"]["files"][0]["features"]["complexity_delta"]["value"] == 1


def test_first_commit_and_missing_inputs_are_explicit(git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])

    result = registry.calculate_features(project["project_id"], sha)
    file_features = result["features"]["files"][0]["features"]

    assert file_features["complexity_delta"] == {"value": None, "available": False, "reason": "analysis_missing_or_no_parent"}
    assert file_features["dependency_fan_in"]["reason"] == "graph_snapshot_missing"
    assert file_features["prior_known_defect_count"]["reason"] == "defect_source_unavailable"


def test_rename_keeps_old_and_new_paths_in_lineage(git_repository: Path) -> None:
    old = git_repository / "old.py"
    old.write_text("value = 1\n", encoding="utf-8")
    _commit(git_repository, "add")
    _git(git_repository, "mv", "old.py", "new.py")
    _commit(git_repository, "rename")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])

    item = registry.calculate_features(project["project_id"], sha)["features"]["files"][0]
    assert item["status"] == "R"
    assert item["path"] == "new.py"
    assert item["old_path"] == "old.py"
    assert item["new_path"] == "new.py"


def test_incomplete_analysis_is_not_a_zero(git_repository: Path, monkeypatch) -> None:
    source = git_repository / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    sha = _git(git_repository, "rev-parse", "HEAD")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    registry.analyze_commit(project["project_id"], sha)
    with registry.session_factory() as session:
        from app.models.analysis import AnalysisArtifact
        artifact = session.query(AnalysisArtifact).one()
        artifact.completeness = "partial"
        artifact.status = "partial"
        session.commit()

    result = registry.calculate_features(project["project_id"], sha)
    assert result["features"]["commit"]["parse_confidence"]["value"] == 1.0
    assert result["features"]["commit"]["parse_completeness"]["value"] == "partial"


def test_features_are_isolated_by_project(git_repository: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    _git(other, "config", "user.name", "Test Author")
    _git(other, "config", "user.email", "test@example.com")
    (git_repository / "module.py").write_text("one = 1\n", encoding="utf-8")
    _commit(git_repository, "first")
    (other / "module.py").write_text("two = 2\n", encoding="utf-8")
    _commit(other, "first")
    first_sha = _git(git_repository, "rev-parse", "HEAD")
    other_sha = _git(other, "rev-parse", "HEAD")

    registry = ProjectRegistry(tmp_path / "data")
    project = registry.register_project("one", str(git_repository))
    other_project = registry.register_project("two", str(other))
    registry.bootstrap_history(project["project_id"])
    registry.bootstrap_history(other_project["project_id"])

    one = registry.calculate_features(project["project_id"], first_sha)
    two = registry.calculate_features(other_project["project_id"], other_sha)
    assert one["project_id"] != two["project_id"]
    with pytest.raises(ValueError):
        registry.feature_status(project["project_id"], other_sha)


def _commit(repository: Path, message: str) -> None:
    _git(repository, "add", ".")
    _git(repository, "commit", "-m", message, "-q")


def _git(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], check=True,
                          capture_output=True, text=True).stdout.strip()
