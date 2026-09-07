from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

import app.config as config_module
from app.services.project_registry import ProjectRegistry


def test_bootstrap_history_parses_commits_and_numstat(git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("def first():\n    return 1\n", encoding="utf-8")
    _commit(git_repository, "Add first function")
    source.write_text("def first():\n    return 2\n\ndef second():\n    return 3\n", encoding="utf-8")
    _commit(git_repository, "Update functions")

    registry = ProjectRegistry(git_repository.parent / "registry-data")
    project = registry.register_project(None, str(git_repository))
    result = registry.bootstrap_history(project["project_id"], max_commits=10)

    assert result["commits_analyzed"] == 2
    assert [commit["summary"] for commit in result["history"]] == [
        "Add first function",
        "Update functions",
    ]
    assert result["history"][1]["files_changed"] == [
        {"path": "module.py", "added": 4, "deleted": 1}
    ]
    assert registry.list_projects()[0]["state"]["historical_commits"] == 2


def test_registration_is_idempotent_and_canonicalizes_git_subdirectories(tmp_path: Path, git_repository: Path) -> None:
    registry = ProjectRegistry(tmp_path / "registry-data")
    nested = git_repository / "nested"
    nested.mkdir()

    first = registry.register_project("First", str(git_repository))
    duplicate = registry.register_project("Renamed", str(nested))

    assert duplicate["project_id"] == first["project_id"]
    assert duplicate["name"] == "Renamed"
    assert len(registry.list_projects()) == 1


def test_registration_assigns_distinct_ids_to_different_repositories(tmp_path: Path, git_repository: Path) -> None:
    import subprocess

    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "-C", str(other), "init", "-q"], check=True)
    registry = ProjectRegistry(tmp_path / "registry-data")

    first = registry.register_project(None, str(git_repository))
    second = registry.register_project(None, str(other))

    assert first["project_id"] != second["project_id"]


def test_legacy_registry_entries_are_enriched_without_data_loss(tmp_path: Path, git_repository: Path) -> None:
    data_dir = tmp_path / "registry-data"
    data_dir.mkdir()
    registry_file = data_dir / "project-registry.json"
    legacy = {"name": "Legacy", "path": str(git_repository), "active": True, "historical_commits": 3}
    registry_file.write_text(json.dumps([legacy]), encoding="utf-8")

    projects = ProjectRegistry(data_dir).list_projects()
    saved = json.loads(registry_file.read_text(encoding="utf-8"))[0]

    assert projects[0]["name"] == "Legacy"
    assert projects[0]["state"]["historical_commits"] == 3
    assert projects[0]["project_id"] == saved["project_id"]


import app.services.project_registry as registry_module


def test_arbitrary_repo_path_is_allowed_by_default(tmp_path: Path, git_repository: Path) -> None:
    # No CODEORACLE_ALLOWED_REPOSITORY_ROOTS set -> allowlist not enforced.
    assert config_module.settings.enforce_repo_allowlist is False
    registry = ProjectRegistry(tmp_path / "registry-data")
    project = registry.register_project("Anywhere", str(git_repository))
    assert project["project_id"]


def test_allowlist_is_enforced_when_opted_in(git_repository: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        registry_module,
        "settings",
        dataclasses.replace(
            registry_module.settings,
            enforce_repo_allowlist=True,
            allowed_repository_roots=(git_repository.parent / "somewhere-else",),
        ),
    )
    # data_dir == settings.data_dir here, so the tests-only escape hatch is off.
    registry = ProjectRegistry(registry_module.settings.data_dir)
    with pytest.raises(ValueError, match="outside configured allowed roots"):
        registry.register_project("Blocked", str(git_repository))


def _commit(repository: Path, message: str) -> None:
    import subprocess

    subprocess.run(["git", "-C", str(repository), "add", "module.py"], check=True)
    subprocess.run(["git", "-C", str(repository), "commit", "-m", message, "-q"], check=True)
