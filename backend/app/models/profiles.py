from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AnalysisProfile(Base):
    __tablename__ = "analysis_profiles"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_analysis_profile_scope"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    domain: Mapped[str] = mapped_column(String(8), nullable=False)
    scanner_selection: Mapped[str] = mapped_column(Text, nullable=False)
    analyzer_selection: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_depth: Mapped[str] = mapped_column(String(16), nullable=False)
    resource_limits: Mapped[str] = mapped_column(Text, nullable=False)
    retention_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_policy: Mapped[str] = mapped_column(String(32), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ci_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    non_interactive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    configuration_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
