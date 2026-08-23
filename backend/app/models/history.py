from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class CommitRecord(Base):
    __tablename__ = "commit_records"
    __table_args__ = (UniqueConstraint("project_id", "sha", name="uq_commit_project_sha"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    sha: Mapped[str] = mapped_column(String(40), nullable=False)
    author: Mapped[str] = mapped_column(String(512), nullable=False)
    authored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)

    parents: Mapped[list[CommitParentRecord]] = relationship(
        back_populates="commit", cascade="all, delete-orphan", order_by="CommitParentRecord.parent_order"
    )
    changed_files: Mapped[list[ChangedFileRecord]] = relationship(
        back_populates="commit", cascade="all, delete-orphan"
    )


class CommitParentRecord(Base):
    __tablename__ = "commit_parents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "commit_sha"],
            ["commit_records.project_id", "commit_records.sha"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "project_id", "commit_sha", "parent_sha", "parent_order", name="uq_commit_parent"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    commit_sha: Mapped[str] = mapped_column(
        String(40), nullable=False
    )
    parent_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    parent_order: Mapped[int] = mapped_column(Integer, nullable=False)

    commit: Mapped[CommitRecord] = relationship(back_populates="parents")


class RefRecord(Base):
    __tablename__ = "ref_records"
    __table_args__ = (UniqueConstraint("project_id", "ref_name", name="uq_ref_project_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ref_name: Mapped[str] = mapped_column(String(1024), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    ref_type: Mapped[str] = mapped_column(String(32), nullable=False)


class SyncRun(Base):
    __tablename__ = "sync_runs"
    __table_args__ = (UniqueConstraint("project_id", "ref_name", "target_head", name="uq_sync_target"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    ref_name: Mapped[str] = mapped_column(String(1024), nullable=False)
    target_head: Mapped[str] = mapped_column(String(40), nullable=False)
    cursor_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    total_commits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_commits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    batch_size: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ChangedFileRecord(Base):
    __tablename__ = "changed_file_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    commit_id: Mapped[int] = mapped_column(
        ForeignKey("commit_records.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    old_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    additions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deletions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_binary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    commit: Mapped[CommitRecord] = relationship(back_populates="changed_files")
