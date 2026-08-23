from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class FeatureRecord(Base):
    __tablename__ = "feature_records"
    __table_args__ = (
        UniqueConstraint("project_id", "commit_sha", "feature_version", "profile_name", "profile_configuration_hash", name="uq_feature_scope"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    commit_sha: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    feature_version: Mapped[str] = mapped_column(String(64), nullable=False)
    features: Mapped[str] = mapped_column(Text, nullable=False)
    lineage: Mapped[str] = mapped_column(Text, nullable=False)
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    profile_name: Mapped[str] = mapped_column(String(64), nullable=False, default="DEFAULT")
    profile_configuration_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    profile_configuration_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
