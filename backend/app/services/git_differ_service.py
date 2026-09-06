"""Aggregated git diff between two refs.

Uses *GitPython* to resolve refs, compute the merge-base, and collect a
list of changed files with their change-type and diff-stat.  The
``ProjectRegistry`` provides the mapping from ``project_id`` to a local
repository path.
"""

from __future__ import annotations

from collections import namedtuple
from pathlib import Path
from typing import Any

import git

from app.services.project_registry import ProjectRegistry

ChangeType = namedtuple("ChangeType", ["value"])
CHANGE_ADD = ChangeType("A")
CHANGE_MODIFY = ChangeType("M")
CHANGE_DELETE = ChangeType("D")
CHANGE_RENAME = ChangeType("R")

ChangedFile = namedtuple(
    "ChangedFile",
    ["filename", "change_type", "old_sha", "new_sha", "diff_stat"],
)

ErrorInfo = namedtuple("ErrorInfo", ["code", "message"])


class GitDifferService:
    """Compute aggregated diffs between two git refs.

    Parameters
    ----------
    project_registry:
        Used to resolve ``project_id`` to a local repository path.
    """

    def __init__(self, project_registry: ProjectRegistry | None = None) -> None:
        self._project_registry = project_registry

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def compute_aggregated_diff(
        self,
        project_id: str,
        branch: str,
        baseline: str = "main",
        *,
        repo_path: str | Path | None = None,
    ) -> list[ChangedFile]:
        """Return the list of files changed between *baseline* and *branch*.

        Parameters
        ----------
        project_id:
            Project identifier (used with ``ProjectRegistry`` to resolve the
            repository path when *repo_path* is not given).
        branch:
            The feature/ref branch to diff from.
        baseline:
            The baseline ref (default ``"main"``).
        repo_path:
            Optional explicit path to the git repository.  When provided the
            ``ProjectRegistry`` lookup is bypassed.

        Returns
        -------
        list[ChangedFile]
            Sorted list of changed files.

        Raises
        ------
        ValueError
            When the baseline or branch ref cannot be resolved.
        RuntimeError
            When the git backend encounters an unexpected error.
        """
        resolved_path = self._resolve_repo(project_id, repo_path)
        repo = self._open_repo(resolved_path)

        baseline_commit = self._resolve_ref(repo, baseline, "baseline")
        branch_commit = self._resolve_ref(repo, branch, "branch")

        base = self._merge_base(repo, baseline_commit, branch_commit)
        diffs = base.diff(branch_commit, create_patch=True)

        changed_files: list[ChangedFile] = []
        for diff_item in diffs:
            filename = self._extract_filename(diff_item)
            change_type = self._classify_change(diff_item)
            old_sha = self._extract_old_sha(diff_item)
            new_sha = self._extract_new_sha(diff_item)
            diff_stat = self._compute_diff_stat(diff_item)
            changed_files.append(ChangedFile(filename, change_type, old_sha, new_sha, diff_stat))

        changed_files.sort(key=lambda cf: cf.filename)
        return changed_files

    def read_blob(
        self,
        project_id: str,
        blob_sha: str,
        *,
        repo_path: str | Path | None = None,
    ) -> str | None:
        """Return the decoded text of a git blob.

        Returns ``None`` for an empty sha (added/deleted side of a diff) or when
        the object cannot be read.
        """
        if not blob_sha:
            return None
        repo = self._open_repo(self._resolve_repo(project_id, repo_path))
        try:
            return repo.git.cat_file("-p", blob_sha)
        except git.exc.GitCommandError:
            return None

    def head_commit_message(
        self,
        project_id: str,
        ref: str,
        *,
        repo_path: str | Path | None = None,
    ) -> str:
        """Return the subject+body of the tip commit of *ref* (empty on failure)."""
        repo = self._open_repo(self._resolve_repo(project_id, repo_path))
        try:
            return repo.commit(ref).message.strip()
        except (git.exc.GitCommandError, git.exc.BadName, ValueError):
            return ""

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_repo(
        self,
        project_id: str,
        repo_path: str | Path | None,
    ) -> Path:
        if repo_path is not None:
            return Path(repo_path).expanduser().resolve()

        if self._project_registry is None:
            raise RuntimeError(
                "No project_registry and no repo_path supplied – cannot resolve repository"
            )

        projects = self._project_registry.list_projects()
        for proj in projects:
            if proj["project_id"] == project_id:
                return Path(proj["repo_path"]).expanduser().resolve()

        raise ValueError(f"Unknown project_id: {project_id}")

    @staticmethod
    def _open_repo(path: Path) -> git.Repo:
        try:
            return git.Repo(path)
        except git.exc.InvalidGitRepositoryError as exc:
            raise RuntimeError(f"Invalid git repository at {path}") from exc

    @staticmethod
    def _resolve_ref(
        repo: git.Repo, ref: str, label: str
    ) -> git.Commit:
        try:
            return repo.commit(ref)
        except (git.exc.GitCommandError, git.exc.BadName):
            raise ValueError(f"{label} ref not found: {ref}")

    @staticmethod
    def _merge_base(
        repo: git.Repo,
        baseline: git.Commit,
        branch: git.Commit,
    ) -> git.Commit:
        try:
            bases = repo.merge_base(baseline, branch)
        except git.exc.GitCommandError as exc:
            raise RuntimeError("git backend unavailable") from exc
        if not bases:
            raise RuntimeError("repository state invalid – no merge-base found")
        return bases[0]

    @staticmethod
    def _extract_filename(diff_item: git.Diff) -> str:
        if diff_item.new_file:
            return diff_item.b_path or diff_item.a_path or ""
        return diff_item.b_path or diff_item.a_path or ""

    @staticmethod
    def _classify_change(diff_item: git.Diff) -> ChangeType:
        if diff_item.renamed_file:
            return CHANGE_RENAME
        if diff_item.deleted_file:
            return CHANGE_DELETE
        if diff_item.new_file:
            return CHANGE_ADD
        return CHANGE_MODIFY

    @staticmethod
    def _extract_old_sha(diff_item: git.Diff) -> str:
        if diff_item.a_blob is not None:
            return diff_item.a_blob.hexsha
        return ""

    @staticmethod
    def _extract_new_sha(diff_item: git.Diff) -> str:
        if diff_item.b_blob is not None:
            return diff_item.b_blob.hexsha
        return ""

    @staticmethod
    def _compute_diff_stat(diff_item: git.Diff) -> dict[str, Any]:
        stat: dict[str, Any] = {}
        raw_diff = diff_item.diff.decode("utf-8", errors="replace") if diff_item.diff else ""
        added = 0
        removed = 0
        for line in raw_diff.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                added += 1
            elif line.startswith("-") and not line.startswith("---"):
                removed += 1
        stat["added_lines"] = added
        stat["removed_lines"] = removed
        return stat
