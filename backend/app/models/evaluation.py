from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class EvaluationReportRecord(Base):
    __tablename__ = "evaluation_reports"
    __table_args__ = (UniqueConstraint("project_id", "configuration_hash", "predictor_version", "profile_name", name="uq_evaluation_scope"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    predictor_version: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_name: Mapped[str] = mapped_column(String(64), nullable=False, default="DEFAULT")
    profile_configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    report: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
