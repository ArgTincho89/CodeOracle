from __future__ import annotations

import subprocess
from pathlib import Path

from sqlalchemy import func, select

from app.models.history import ChangedFileRecord, CommitParentRecord, CommitRecord, RefRecord, SyncRun
from app.services.history_service import HistoryService
from app.services.project_registry import ProjectRegistry


def test_history_is_persisted_idempotently_with_parent_order_and_refs(
    git_repository: Path,
) -> None:
    source = git_repository / "module.py"
    source.write_text("one = 1\n", encoding="utf-8")
    _git(git_repository, "add", "module.py")
    _git(git_repository, "commit", "-m", "first")
    source.write_text("one = 1\ntwo = 2\n", encoding="utf-8")
    _git(git_repository, "add", "module.py")
    _git(git_repository, "commit", "-m", "second")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    first = registry.bootstrap_history(project["project_id"])
    second = registry.bootstrap_history(project["project_id"])

    assert len(first["history"]) == len(second["history"]) == 2
    assert second["history"][1]["parents"] == [first["history"][0]["sha"]]
    assert second["history"][1]["files_changed"][0]["added"] == 1

    with registry.session_factory() as session:
        assert session.scalar(select(func.count(CommitRecord.id))) == 2
        assert session.scalar(select(func.count(CommitParentRecord.id))) == 1
        assert session.scalar(select(func.count(RefRecord.id))) >= 1

    restarted = ProjectRegistry(git_repository.parent / "data")
    assert restarted.stored_history(project["project_id"])["commits_analyzed"] == 2


def test_history_preserves_rename_and_binary_file_metadata(
    git_repository: Path,
) -> None:
    text_file = git_repository / "old.txt"
    text_file.write_text("stable content\n", encoding="utf-8")
    _git(git_repository, "add", "old.txt")
    _git(git_repository, "commit", "-m", "add text")
    _git(git_repository, "mv", "old.txt", "new.txt")
    _git(git_repository, "commit", "-m", "rename text")
    binary_file = git_repository / "image.bin"
    binary_file.write_bytes(b"\x00\x01\x02\x03")
    _git(git_repository, "add", "image.bin")
    _git(git_repository, "commit", "-m", "add binary")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    result = registry.bootstrap_history(project["project_id"])

    rename = result["history"][1]["files_changed"][0]
    binary = result["history"][2]["files_changed"][0]
    assert rename["status"] == "R"
    assert rename["old_path"] == "old.txt"
    assert rename["new_path"] == "new.txt"
    assert binary["status"] == "A"
    assert binary["is_binary"] is True

    with registry.session_factory() as session:
        saved_rename = session.scalars(
            select(ChangedFileRecord).where(ChangedFileRecord.status == "R")
        ).one()
        assert saved_rename.old_path == "old.txt"
        assert saved_rename.new_path == "new.txt"


def test_sync_backfills_more_than_200_commits_in_batches(git_repository: Path) -> None:
    source = git_repository / "history.txt"
    for index in range(205):
        source.write_text(f"{index}\n", encoding="utf-8")
        _git(git_repository, "add", "history.txt")
        _git(git_repository, "commit", "-m", f"commit {index}")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    result = registry.sync_history(project["project_id"], batch_size=17)

    assert result["state"] == "completed"
    assert result["total_commits"] == result["processed_commits"] == 205
    first_page = registry.stored_history(project["project_id"], limit=200)
    second_page = registry.stored_history(project["project_id"], limit=200, offset=200)
    assert first_page["commits_analyzed"] == first_page["total_commits"] == 205
    assert len(first_page["history"]) == 200
    assert first_page["has_more"] is True
    assert first_page["next_offset"] == 200
    assert len(second_page["history"]) == 5
    assert second_page["offset"] == 200
    assert second_page["has_more"] is False
    assert [commit["sha"] for commit in first_page["history"] + second_page["history"]] == [
        commit["sha"] for commit in registry.stored_history(project["project_id"], limit=205)["history"]
    ]


def test_sync_processes_only_new_commits_on_fast_forward_and_is_idempotent(
    git_repository: Path, monkeypatch,
) -> None:
    source = git_repository / "history.txt"
    for index in range(2):
        source.write_text(f"{index}\n", encoding="utf-8")
        _git(git_repository, "add", "history.txt")
        _git(git_repository, "commit", "-m", f"base {index}")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.sync_history(project["project_id"])

    for index in range(2, 4):
        source.write_text(f"{index}\n", encoding="utf-8")
        _git(git_repository, "add", "history.txt")
        _git(git_repository, "commit", "-m", f"advance {index}")

    processed: list[str] = []
    original = HistoryService._save_commit

    def record_processed(service, project_id, root, sha):
        processed.append(sha)
        return original(service, project_id, root, sha)

    monkeypatch.setattr(HistoryService, "_save_commit", record_processed)
    advanced = registry.sync_history(project["project_id"])
    repeated = registry.sync_history(project["project_id"])

    assert advanced["total_commits"] == advanced["processed_commits"] == 2
    assert len(processed) == 2
    assert repeated["state"] == "completed"
    assert len(processed) == 2
    assert registry.stored_history(project["project_id"], limit=10)["total_commits"] == 4


def test_sync_resumes_after_failed_batch_without_duplicates(
    git_repository: Path, monkeypatch, 
) -> None:
    source = git_repository / "history.txt"
    for index in range(5):
        source.write_text(f"{index}\n", encoding="utf-8")
        _git(git_repository, "add", "history.txt")
        _git(git_repository, "commit", "-m", f"commit {index}")

    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    original = HistoryService._save_commit
    calls = 0

    def fail_once(service, project_id, root, sha):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("interrupted")
        return original(service, project_id, root, sha)

    monkeypatch.setattr(HistoryService, "_save_commit", fail_once)
    failed = registry.sync_history(project["project_id"], batch_size=2)
    assert failed["state"] == "failed"
    assert failed["processed_commits"] == 2

    monkeypatch.setattr(HistoryService, "_save_commit", original)
    resumed = registry.sync_history(project["project_id"], batch_size=2)
    repeated = registry.sync_history(project["project_id"], batch_size=2)
    assert resumed["state"] == repeated["state"] == "completed"
    assert resumed["processed_commits"] == repeated["processed_commits"] == 5
    with registry.session_factory() as session:
        assert session.scalar(select(func.count(CommitRecord.id))) == 5
        assert session.scalar(select(func.count(SyncRun.id))) == 1


def test_sync_reports_ref_rewind_without_deleting_history(git_repository: Path) -> None:
    source = git_repository / "history.txt"
    for index in range(3):
        source.write_text(f"{index}\n", encoding="utf-8")
        _git(git_repository, "add", "history.txt")
        _git(git_repository, "commit", "-m", f"commit {index}")
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.sync_history(project["project_id"])
    old_head = _git_output(git_repository, "rev-parse", "HEAD")
    _git(git_repository, "reset", "--hard", "HEAD~1")

    result = registry.sync_history(project["project_id"])
    assert result["state"] == "failed"
    assert "rewind or force-push" in result["error"]
    with registry.session_factory() as session:
        assert session.scalar(select(func.count(CommitRecord.id))) == 3
        assert session.scalar(select(RefRecord.commit_sha).where(RefRecord.project_id == project["project_id"], RefRecord.ref_name == "HEAD")) == _git_output(git_repository, "rev-parse", "HEAD")
    assert old_head != _git_output(git_repository, "rev-parse", "HEAD")


def _git(repository: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repository), *args], check=True, capture_output=True, text=True)


def _git_output(repository: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *args], check=True, capture_output=True, text=True
    ).stdout.strip()
