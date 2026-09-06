"""
SQLAlchemy ORM models for CodeOracle QA Oracle (Phases 0-5).

Tracks branch impact analysis, symbol changes, impact nodes, test recommendations,
and per-function defect history for the learning loop.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


def _utcnow() -> datetime:
    """Current UTC time, evaluated per row (not frozen at import)."""
    return datetime.now(timezone.utc)


def _parse_dt(value: Any) -> datetime | None:
    """Accept a datetime, an ISO-8601 string, or None (for ``from_dict``)."""
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)


class BranchImpactAnalysis(Base):
    """Cache for branch impact analysis results (Phase 1)."""

    __tablename__ = "branch_impact_analyses"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "branch", "baseline", name="uq_branch_impact_scope"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    branch: Mapped[str] = mapped_column(String(255), nullable=False)
    baseline: Mapped[str] = mapped_column(String(255), nullable=False, default="main")
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="pending", index=True
    )  # pending, processing, completed, failed
    is_bug_fix: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_bug_fix_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cached_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
    )
    # Serialized ImpactAnalysis payload for the cache layer (Task 1.7). The
    # normalized child tables remain the queryable store; this is the
    # fast round-trip blob keyed by (project_id, branch, baseline).
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    symbol_changes: Mapped[list[SymbolChange]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )
    impact_nodes: Mapped[list[ImpactNode]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )
    test_recommendations: Mapped[list[TestRecommendation]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )

    def is_cached(self) -> bool:
        """Return True when the cached analysis has not yet expired."""
        if self.cached_until is None:
            return False
        return self.cached_until > datetime.now(timezone.utc)

    def invalidate_cache(self) -> None:
        """Mark the cached copy as expired immediately."""
        self.cached_until = datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the analysis metadata to a JSON-friendly dict."""
        return {
            "id": self.id,
            "project_id": self.project_id,
            "branch": self.branch,
            "baseline": self.baseline,
            "status": self.status,
            "is_bug_fix": self.is_bug_fix,
            "is_bug_fix_manual": self.is_bug_fix_manual,
            "error_message": self.error_message,
            "computed_at": self.computed_at.isoformat() if self.computed_at else None,
            "cached_until": self.cached_until.isoformat() if self.cached_until else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "payload": self.payload,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BranchImpactAnalysis":
        """Create an instance from a JSON-friendly dict (used by cache layers)."""
        instance = cls()
        instance.project_id = data.get("project_id", "")
        instance.branch = data.get("branch", "")
        instance.baseline = data.get("baseline", "main")
        instance.status = data.get("status", "pending")
        instance.is_bug_fix = data.get("is_bug_fix")
        instance.is_bug_fix_manual = data.get("is_bug_fix_manual", False)
        instance.error_message = data.get("error_message")
        instance.computed_at = _parse_dt(data.get("computed_at"))
        instance.cached_until = _parse_dt(data.get("cached_until"))
        instance.payload = data.get("payload")
        return instance


class SymbolChange(Base):
    """Tracks which symbols (functions, classes, methods) changed in a branch."""

    __tablename__ = "symbol_changes"
    __table_args__ = (
        UniqueConstraint(
            "analysis_id", "symbol_name", "file_path", name="uq_symbol_change_scope"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("branch_impact_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    branch: Mapped[str] = mapped_column(String(255), nullable=False)
    symbol_name: Mapped[str] = mapped_column(String(512), nullable=False)
    symbol_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    language: Mapped[str | None] = mapped_column(String(50), nullable=True)
    file_path: Mapped[str] = mapped_column(String(512), nullable=False)
    change_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # added, modified, removed
    old_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    analysis: Mapped[BranchImpactAnalysis] = relationship(back_populates="symbol_changes")

    def is_signature_change(self) -> bool:
        """Return True when the symbol's public signature differs between versions."""
        if self.change_type in ("removed", "added"):
            return True
        return self.old_signature != self.new_signature

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "analysis_id": self.analysis_id,
            "symbol_name": self.symbol_name,
            "symbol_type": self.symbol_type,
            "language": self.language,
            "file_path": self.file_path,
            "change_type": self.change_type,
            "old_signature": self.old_signature,
            "new_signature": self.new_signature,
        }


class ImpactNode(Base):
    """BFS traversal result: a symbol transitively impacted by a changed symbol."""

    __tablename__ = "impact_nodes"
    __table_args__ = (
        UniqueConstraint(
            "analysis_id",
            "source_symbol_name",
            "target_symbol_name",
            name="uq_impact_node_scope",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("branch_impact_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    source_symbol_id: Mapped[int | None] = mapped_column(
        ForeignKey("symbol_changes.id", ondelete="CASCADE"), nullable=True
    )
    source_symbol_name: Mapped[str] = mapped_column(String(512), nullable=False)
    target_symbol_name: Mapped[str] = mapped_column(String(512), nullable=False)
    target_file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    distance: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    call_frequency: Mapped[str | None] = mapped_column(String(50), nullable=True)
    call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    analysis: Mapped[BranchImpactAnalysis] = relationship(back_populates="impact_nodes")

    def confidence_str(self) -> str:
        """Return the confidence as a human-readable percentage string."""
        return f"{self.confidence * 100:.1f}%"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "analysis_id": self.analysis_id,
            "source_symbol_name": self.source_symbol_name,
            "target_symbol_name": self.target_symbol_name,
            "target_file_path": self.target_file_path,
            "distance": self.distance,
            "confidence": self.confidence,
            "call_frequency": self.call_frequency,
            "call_count": self.call_count,
        }


class TestRecommendation(Base):
    """QA test recommendation produced by Phase 3 scoring."""

    __tablename__ = "test_recommendations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("branch_impact_analyses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    priority: Mapped[int | None] = mapped_column(Integer, nullable=True)
    test_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # direct, transitive, regression, external
    function_name: Mapped[str] = mapped_column(String(512), nullable=False)
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    language: Mapped[str | None] = mapped_column(String(50), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    distance: Mapped[int | None] = mapped_column(Integer, nullable=True)
    call_frequency: Mapped[str | None] = mapped_column(String(50), nullable=True)
    test_scenarios: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    estimated_effort_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    external_service: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    analysis: Mapped[BranchImpactAnalysis] = relationship(
        back_populates="test_recommendations"
    )

    def to_markdown(self) -> str:
        """Return a Markdown snippet describing this recommendation."""
        lines = [
            f"#### `{self.function_name}`"
            + (f" in {self.file_path}" if self.file_path else ""),
            f"- **Type**: {self.test_type}",
            f"- **Confidence**: {self.confidence_str()}",
            f"- **Reason**: {self.reason or 'N/A'}",
        ]
        if self.distance is not None:
            lines.append(f"- **Distance**: {self.distance}")
        if self.estimated_effort_minutes is not None:
            lines.append(f"- **Estimated effort**: {self.estimated_effort_minutes} min")
        if self.test_scenarios:
            lines.append("- **Test scenarios**:")
            for scenario in self.test_scenarios:
                lines.append(f"  - [ ] {scenario}")
        return "\n".join(lines)

    def confidence_str(self) -> str:
        """Return the confidence as a human-readable percentage string."""
        return f"{self.confidence * 100:.1f}%"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "analysis_id": self.analysis_id,
            "priority": self.priority,
            "test_type": self.test_type,
            "function_name": self.function_name,
            "file_path": self.file_path,
            "language": self.language,
            "confidence": self.confidence,
            "reason": self.reason,
            "distance": self.distance,
            "call_frequency": self.call_frequency,
            "test_scenarios": self.test_scenarios,
            "estimated_effort_minutes": self.estimated_effort_minutes,
            "external_service": self.external_service,
        }


class DefectHistoryPerFunction(Base):
    """Historical defect counts per function for the learning loop (Phase 3)."""

    __tablename__ = "defect_history_per_function"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "function_name", name="uq_defect_history_function"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    function_name: Mapped[str] = mapped_column(String(512), nullable=False)
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    bug_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_bug_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    bug_dates: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
    )

    def increment_bug_count(self) -> None:
        """Increment the bug counter and persist the date in the audit trail."""
        self.bug_count += 1
        self.update_last_bug_date()

    def update_last_bug_date(self) -> None:
        """Record today as the most recent bug date."""
        today = datetime.now(timezone.utc)
        self.last_bug_date = today
        if self.bug_dates is None:
            self.bug_dates = []
        self.bug_dates.append(today.date().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "function_name": self.function_name,
            "file_path": self.file_path,
            "bug_count": self.bug_count,
            "last_bug_date": self.last_bug_date.isoformat() if self.last_bug_date else None,
            "bug_dates": self.bug_dates,
        }
