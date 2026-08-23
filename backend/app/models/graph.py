from __future__ import annotations

from typing import Any

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class RepositoryRecord(Base):
    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True, index=True)

    nodes: Mapped[list[CodeNode]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    edges: Mapped[list[GraphEdge]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    snapshots: Mapped[list[GraphSnapshot]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )


class GraphSnapshot(Base):
    __tablename__ = "graph_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "commit_sha", "analyzer_version", "configuration_hash",
            name="uq_graph_snapshot_scope",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    analyzer_version: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    completeness: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    repository_id: Mapped[int | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True
    )

    repository: Mapped[RepositoryRecord | None] = relationship(back_populates="snapshots")
    nodes: Mapped[list[CodeNode]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )
    edges: Mapped[list[GraphEdge]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )


class CodeNode(Base):
    __tablename__ = "code_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("graph_snapshots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    node_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    node_type: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(1024), nullable=False)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    symbol_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_external: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    node_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    repository: Mapped[RepositoryRecord] = relationship(back_populates="nodes")
    snapshot: Mapped[GraphSnapshot] = relationship(back_populates="nodes")


class GraphEdge(Base):
    __tablename__ = "graph_edges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("graph_snapshots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(1024), nullable=False)
    target: Mapped[str] = mapped_column(String(1024), nullable=False)
    relation: Mapped[str] = mapped_column(String(64), nullable=False)
    edge_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    repository: Mapped[RepositoryRecord] = relationship(back_populates="edges")
    snapshot: Mapped[GraphSnapshot] = relationship(back_populates="edges")
