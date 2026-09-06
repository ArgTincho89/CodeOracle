"""Unit tests for GitDifferService.

These tests build small throwaway git repositories on disk and verify the
aggregated diff algorithm against the actual repository state.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.services.git_differ_service import (
    CHANGE_ADD,
    CHANGE_DELETE,
    CHANGE_MODIFY,
    CHANGE_RENAME,
    ChangedFile,
    GitDifferService,
)


def _git(repository: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repository), *args],
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repo with a 'main' branch and a 'feature' branch."""
    repository = tmp_path / "sample-repo"
    repository.mkdir()

    _git(repository, "init", "-q")
    _git(repository, "config", "user.name", "Test Author")
    _git(repository, "config", "user.email", "test@example.com")
    _git(repository, "checkout", "-q", "-b", "main")

    # Baseline commit on main
    (repository / "alpha.py").write_text("def alpha():\n    return 1\n", encoding="utf-8")
    (repository / "beta.py").write_text("def beta():\n    return 2\n", encoding="utf-8")
    _git(repository, "add", ".")
    _git(repository, "commit", "-q", "-m", "baseline")

    # Feature branch diverges
    _git(repository, "checkout", "-q", "-b", "feature")

    return repository


class TestGitDifferService:
    """Verify change detection against real git repos."""

    def _service(self) -> GitDifferService:
        return GitDifferService()

    def test_normal_modification(self, repo: Path) -> None:
        (repo / "alpha.py").write_text("def alpha():\n    return 10\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "modify alpha")

        service = self._service()
        result = service.compute_aggregated_diff("proj", "feature", "main", repo_path=repo)

        assert len(result) == 1
        assert result[0].filename == "alpha.py"
        assert result[0].change_type == CHANGE_MODIFY
        assert result[0].old_sha
        assert result[0].new_sha
        assert result[0].diff_stat["added_lines"] >= 1

    def test_deleted_file(self, repo: Path) -> None:
        _git(repo, "rm", "-q", "beta.py")
        _git(repo, "commit", "-q", "-m", "delete beta")

        service = self._service()
        result = service.compute_aggregated_diff("proj", "feature", "main", repo_path=repo)

        assert len(result) == 1
        assert result[0].filename == "beta.py"
        assert result[0].change_type == CHANGE_DELETE

    def test_added_file(self, repo: Path) -> None:
        (repo / "gamma.py").write_text("def gamma():\n    return 3\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "add gamma")

        service = self._service()
        result = service.compute_aggregated_diff("proj", "feature", "main", repo_path=repo)

        assert len(result) == 1
        assert result[0].filename == "gamma.py"
        assert result[0].change_type == CHANGE_ADD
        assert result[0].old_sha == ""  # no old blob

    def test_no_changes_returns_empty(self, repo: Path) -> None:
        # Feature branch has no commits beyond baseline; merge-base == branch.
        _git(repo, "checkout", "-q", "main")
        _git(repo, "checkout", "-q", "-b", "sibling")

        service = self._service()
        result = service.compute_aggregated_diff("proj", "sibling", "main", repo_path=repo)

        assert result == []

    def test_missing_branch_raises_value_error(self, repo: Path) -> None:
        service = self._service()
        with pytest.raises(ValueError, match="branch ref not found"):
            service.compute_aggregated_diff("proj", "nope", "main", repo_path=repo)

    def test_missing_baseline_raises_value_error(self, repo: Path) -> None:
        service = self._service()
        with pytest.raises(ValueError, match="baseline ref not found"):
            service.compute_aggregated_diff("proj", "feature", "nope", repo_path=repo)

    def test_result_sorted_by_filename(self, repo: Path) -> None:
        (repo / "zeta.py").write_text("def zeta():\n    return 26\n", encoding="utf-8")
        (repo / "alpha.py").write_text("def alpha():\n    return 42\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "modify several")

        service = self._service()
        result = service.compute_aggregated_diff("proj", "feature", "main", repo_path=repo)

        filenames = [cf.filename for cf in result]
        assert filenames == sorted(filenames)

    def test_unknown_project_without_registry(self, repo: Path) -> None:
        service = GitDifferService(project_registry=None)
        with pytest.raises(RuntimeError, match="project_registry"):
            service.compute_aggregated_diff("unknown", "feature", "main")

    def test_repo_path_type_accepted(self, repo: Path) -> None:
        (repo / "alpha.py").write_text("def alpha():\n    return 7\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "modify")

        service = self._service()
        result = service.compute_aggregated_diff("proj", "feature", "main", repo_path=str(repo))
        assert len(result) == 1

    def test_returns_changedfile_namedtuple(self, repo: Path) -> None:
        service = self._service()
        result = service.compute_aggregated_diff("proj", "feature", "main", repo_path=repo)
        assert isinstance(result, list)
        assert all(isinstance(item, ChangedFile) for item in result)

    def test_read_blob_returns_content_and_handles_missing(self, repo: Path) -> None:
        (repo / "alpha.py").write_text("def alpha():\n    return 99\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "modify alpha")

        service = self._service()
        changed = service.compute_aggregated_diff("proj", "feature", "main", repo_path=repo)
        alpha = next(cf for cf in changed if cf.filename == "alpha.py")

        assert "return 99" in service.read_blob("proj", alpha.new_sha, repo_path=repo)
        assert "return 1" in service.read_blob("proj", alpha.old_sha, repo_path=repo)
        assert service.read_blob("proj", "", repo_path=repo) is None
        assert service.read_blob("proj", "0" * 40, repo_path=repo) is None
