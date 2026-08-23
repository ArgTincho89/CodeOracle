from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class DefectRecord(Base):
    __tablename__ = "defect_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    severity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    categories: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    environments: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    provenance: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    labels: Mapped[list[DefectLabelRecord]] = relationship(
        back_populates="defect", cascade="all, delete-orphan", order_by="DefectLabelRecord.id"
    )
    fixing_commits: Mapped[list[DefectFixingCommitRecord]] = relationship(
        back_populates="defect", cascade="all, delete-orphan", order_by="DefectFixingCommitRecord.id"
    )
    locations: Mapped[list[DefectLocationRecord]] = relationship(
        back_populates="defect", cascade="all, delete-orphan", order_by="DefectLocationRecord.id"
    )


class DefectLabelRecord(Base):
    __tablename__ = "defect_labels"
    __table_args__ = (UniqueConstraint("defect_id", "name", name="uq_defect_label"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defect_records.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    confidence: Mapped[float | None] = mapped_column(nullable=True)
    evidence: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    defect: Mapped[DefectRecord] = relationship(back_populates="labels")


class DefectFixingCommitRecord(Base):
    __tablename__ = "defect_fixing_commits"
    __table_args__ = (UniqueConstraint("defect_id", "commit_sha", name="uq_defect_fixing_commit"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defect_records.id", ondelete="CASCADE"), nullable=False, index=True)
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    defect: Mapped[DefectRecord] = relationship(back_populates="fixing_commits")


class DefectCandidateRecord(Base):
    __tablename__ = "defect_candidates"
    __table_args__ = (UniqueConstraint("defect_id", "fixing_commit_sha", "introducing_commit_sha", "path", "line_start", "line_end", name="uq_defect_candidate_evidence"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defect_records.id", ondelete="CASCADE"), nullable=False, index=True)
    fixing_commit_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    introducing_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    line_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    line_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confidence: Mapped[float] = mapped_column(nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    provenance: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    defect: Mapped[DefectRecord] = relationship()


class DefectLocationRecord(Base):
    __tablename__ = "defect_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defect_records.id", ondelete="CASCADE"), nullable=False, index=True)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(512), nullable=True)
    line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    defect: Mapped[DefectRecord] = relationship(back_populates="locations")
