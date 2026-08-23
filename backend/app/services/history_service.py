from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.history import ChangedFileRecord, CommitParentRecord, CommitRecord, RefRecord, SyncRun


class HistoryService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def ingest(self, project_id: str, repo_path: str, max_commits: int = 200) -> dict[str, Any]:
        self.sync(project_id, repo_path, batch_size=max_commits)
        return self.retrieve_project(project_id, repo_path, limit=max_commits)

    def sync(self, project_id: str, repo_path: str, ref: str = "HEAD", batch_size: int = 50) -> dict[str, Any]:
        root = Path(repo_path).resolve()
        target_head = self._git(root, "rev-parse", ref).stdout.strip()
        previous = self.session.scalar(
            select(RefRecord.commit_sha).where(RefRecord.project_id == project_id, RefRecord.ref_name == ref)
        )
        run = self.session.scalars(
            select(SyncRun)
            .where(SyncRun.project_id == project_id, SyncRun.ref_name == ref, SyncRun.target_head == target_head)
            .order_by(SyncRun.id.desc())
        ).first()
        if run is None:
            run = SyncRun(
                project_id=project_id, ref_name=ref, target_head=target_head, batch_size=batch_size,
                state="queued", created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
            )
            self.session.add(run)
            self.session.commit()
        elif run.state == "completed":
            return self._sync_response(run)
        elif run.state == "failed" and run.error and "rewind or force-push" in run.error:
            return self._sync_response(run)
        if previous and previous != target_head and not self._is_ancestor(root, previous, target_head):
            run.state = "failed"
            run.error = f"Ref rewind or force-push detected: {ref} moved from {previous} to {target_head}"
            run.updated_at = datetime.now(timezone.utc)
            self._save_refs(project_id, root, ref, target_head)
            self.session.commit()
            return self._sync_response(run)

        run.total_commits = self._count_commits(root, ref, exclude_sha=previous)
        run.batch_size = batch_size
        run.state = "running"
        run.error = None
        self.session.commit()
        try:
            offset = run.processed_commits
            while offset < run.total_commits:
                batch = self._enumerate_commits(root, ref, exclude_sha=previous, offset=offset, limit=batch_size)
                if not batch:
                    break
                for sha in batch:
                    exists = self.session.scalar(
                        select(CommitRecord.id).where(CommitRecord.project_id == project_id, CommitRecord.sha == sha)
                    )
                    if not exists:
                        self._save_commit(project_id, root, sha)
                run.cursor_sha = batch[-1]
                run.processed_commits = offset + len(batch)
                run.state = "partial" if run.processed_commits < run.total_commits else "completed"
                run.updated_at = datetime.now(timezone.utc)
                self.session.commit()
                offset += len(batch)
            if offset >= run.total_commits:
                run.state = "completed"
            if run.state == "completed":
                self._save_refs(project_id, root, ref, target_head)
                self.session.commit()
            if run.total_commits == 0:
                run.state = "completed"
                run.updated_at = datetime.now(timezone.utc)
                self._save_refs(project_id, root, ref, target_head)
                self.session.commit()
        except Exception as exc:
            self.session.rollback()
            run = self.session.get(SyncRun, run.id)
            run.state = "failed"
            run.error = str(exc)
            run.updated_at = datetime.now(timezone.utc)
            self.session.commit()
        return self._sync_response(run)

    def sync_status(self, project_id: str, repo_path: str, ref: str = "HEAD") -> dict[str, Any]:
        run = self.session.scalars(
            select(SyncRun).where(SyncRun.project_id == project_id, SyncRun.ref_name == ref).order_by(SyncRun.id.desc())
        ).first()
        if run is None:
            raise ValueError(f"No sync run found for project_id={project_id}, ref={ref}")
        return self._sync_response(run)

    def _sync_response(self, run: SyncRun) -> dict[str, Any]:
        return {"project_id": run.project_id, "ref": run.ref_name, "target_head": run.target_head,
                "state": run.state, "total_commits": run.total_commits, "processed_commits": run.processed_commits,
                "batch_size": run.batch_size, "cursor_sha": run.cursor_sha, "error": run.error}

    def retrieve_project(self, project_id: str, repo_path: str, limit: int = 200, offset: int = 0,
                         file_limit: int = 200) -> dict[str, Any]:
        return self.retrieve(project_id, Path(repo_path).resolve(), limit, offset, file_limit)

    def retrieve(self, project_id: str, repo_path: Path, limit: int = 200, offset: int = 0,
                 file_limit: int = 200) -> dict[str, Any]:
        total_commits = self.session.scalar(
            select(func.count(CommitRecord.id)).where(CommitRecord.project_id == project_id)
        ) or 0
        records = self.session.scalars(
            select(CommitRecord)
            .where(CommitRecord.project_id == project_id)
            .order_by(CommitRecord.authored_at, CommitRecord.id)
            .offset(offset)
            .limit(limit)
        ).all()
        history = []
        files_truncated = False
        for record in records:
            files = list(record.changed_files)
            files_truncated = files_truncated or len(files) > file_limit
            history.append(
                {
                    "sha": record.sha,
                    "author": record.author,
                    "date": record.authored_at.isoformat(),
                    "summary": record.summary,
                    "parents": [parent.parent_sha for parent in record.parents],
                    "files_changed": [self._file_response(file) for file in files[:file_limit]],
                }
            )
        return {
            "project_id": project_id,
            "repo_path": str(repo_path).replace("\\", "/"),
            "commits_analyzed": total_commits,
            "total_commits": total_commits,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(history) < total_commits,
            "next_offset": offset + len(history) if offset + len(history) < total_commits else None,
            "files_truncated": files_truncated,
            "history": history,
        }

    def _count_commits(self, root: Path, ref: str, exclude_sha: str | None = None) -> int:
        args = ["rev-list", "--count", ref]
        if exclude_sha:
            args.append(f"^{exclude_sha}")
        try:
            return int(self._git(root, *args).stdout.strip() or 0)
        except (subprocess.CalledProcessError, ValueError):
            return 0

    def _enumerate_commits(self, root: Path, ref: str, exclude_sha: str | None = None,
                           offset: int = 0, limit: int = 50) -> list[str]:
        try:
            args = ["rev-list", "--reverse", f"--skip={offset}", f"--max-count={limit}", ref]
            if exclude_sha:
                args.append(f"^{exclude_sha}")
            result = self._git(root, *args)
        except subprocess.CalledProcessError:
            return []
        return [line for line in result.stdout.splitlines() if line]

    def _save_commit(self, project_id: str, root: Path, sha: str) -> None:
        metadata = self._git(root, "show", "-s", "--format=%H%x00%an%x00%aI%x00%s%x00%P", sha).stdout
        metadata_parts = metadata.rstrip("\n").split("\0")
        sha_value, author, date, summary = metadata_parts[:4]
        parents_raw = metadata_parts[4] if len(metadata_parts) > 4 else ""
        record = CommitRecord(
            project_id=project_id,
            sha=sha_value,
            author=author,
            authored_at=datetime.fromisoformat(date),
            summary=summary,
        )
        self.session.add(record)
        self.session.flush()
        for order, parent_sha in enumerate(parents_raw.split()):
            self.session.add(
                CommitParentRecord(
                    project_id=project_id,
                    commit_sha=sha_value,
                    parent_sha=parent_sha,
                    parent_order=order,
                )
            )
        for file_data in self._changed_files(root, sha):
            self.session.add(ChangedFileRecord(commit_id=record.id, **file_data))

    def _changed_files(self, root: Path, sha: str) -> list[dict[str, Any]]:
        raw = self._git(root, "diff-tree", "--root", "--no-commit-id", "-r", "-M", "--raw", "-z", sha).stdout
        stats = self._git(root, "diff-tree", "--root", "--no-commit-id", "-r", "-M", "--numstat", "-z", sha).stdout
        raw_records = self._parse_raw(raw)
        stat_records = self._parse_numstat(stats)
        files = []
        for index, raw_record in enumerate(raw_records):
            stat = stat_records[index] if index < len(stat_records) else (None, None, None, None)
            old_path, new_path, status = raw_record
            additions, deletions, stat_old, stat_new = stat
            files.append(
                {
                    "status": status,
                    "old_path": old_path,
                    "new_path": new_path,
                    "additions": additions,
                    "deletions": deletions,
                    "is_binary": additions is None or deletions is None,
                }
            )
        return files

    def _parse_raw(self, output: str) -> list[tuple[str | None, str | None, str]]:
        tokens = output.split("\0")
        records = []
        index = 0
        while index < len(tokens) - 1:
            header = tokens[index]
            index += 1
            if not header.startswith(":"):
                continue
            fields = header.split(" ")
            status = fields[-1]
            old_path = tokens[index]
            index += 1
            new_path = old_path
            if status.startswith(("R", "C")):
                new_path = tokens[index]
                index += 1
            records.append((self._relative_path(old_path), self._relative_path(new_path), status[0]))
        return records

    def _file_response(self, file: ChangedFileRecord) -> dict[str, Any]:
        response: dict[str, Any] = {
            "path": file.new_path or file.old_path or "",
            "added": file.additions if file.additions is not None else 0,
            "deleted": file.deletions if file.deletions is not None else 0,
        }
        if file.status != "M" or file.is_binary:
            response.update(
                {
                    "old_path": file.old_path,
                    "new_path": file.new_path,
                    "status": file.status,
                    "is_binary": file.is_binary,
                }
            )
        return response

    def _parse_numstat(self, output: str) -> list[tuple[int | None, int | None, str | None, str | None]]:
        tokens = output.split("\0")
        records = []
        index = 0
        while index < len(tokens):
            if "\t" not in tokens[index]:
                index += 1
                continue
            added_raw, deleted_raw, path = tokens[index].split("\t", 2)
            index += 1
            stat_path = path
            old_path = None
            new_path = None
            if index < len(tokens) and tokens[index] and "\t" not in tokens[index]:
                # Rename numstat has the old and new paths as consecutive NUL fields.
                if index + 1 < len(tokens) and tokens[index + 1] and tokens[index + 1] != "\n":
                    old_path, new_path = path, tokens[index]
                    index += 1
            records.append(
                (
                    int(added_raw) if added_raw != "-" else None,
                    int(deleted_raw) if deleted_raw != "-" else None,
                    old_path,
                    new_path or stat_path,
                )
            )
        return records

    def _save_refs(self, project_id: str, root: Path, tracked_ref: str, target_head: str) -> None:
        output = self._git(root, "for-each-ref", "--format=%(refname)%00%(objectname)%00%(objecttype)").stdout
        for line in output.splitlines():
            parts = line.split("\0")
            if len(parts) == 3 and parts[0]:
                self._upsert_ref(project_id, parts[0], parts[1], parts[2])
        self._upsert_ref(project_id, tracked_ref, target_head, "commit")

    def _upsert_ref(self, project_id: str, ref_name: str, commit_sha: str, ref_type: str) -> None:
        record = self.session.scalars(
            select(RefRecord).where(RefRecord.project_id == project_id, RefRecord.ref_name == ref_name)
        ).first()
        if record is None:
            record = RefRecord(project_id=project_id, ref_name=ref_name, commit_sha=commit_sha, ref_type=ref_type)
            self.session.add(record)
        else:
            record.commit_sha, record.ref_type = commit_sha, ref_type

    def _is_ancestor(self, root: Path, old: str, new: str) -> bool:
        result = subprocess.run(
            ["git", "-C", str(root), "merge-base", "--is-ancestor", old, new],
            capture_output=True,
            text=True,
        )
        return result.returncode == 0

    def _git(self, root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=True
        )

    def _relative_path(self, path: str | None) -> str | None:
        if path is None:
            return None
        return path.replace("\\", "/")
