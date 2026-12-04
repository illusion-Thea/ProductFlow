"""Saved flexible image sets, immutable evidence and analysis history."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.base import Base, Record, utcnow


class ImageSet(Base, Record):
    __tablename__ = "image_sets"
    __table_args__ = (
        CheckConstraint("row_version > 0 AND draft_revision > 0", name="ck_image_set_versions"),
        CheckConstraint(
            "active_analysis_operation_id IS NULL OR active_planning_operation_id IS NULL",
            name="ck_image_set_one_text_task",
        ),
    )
    title: Mapped[str | None] = mapped_column(String(160))
    product_id: Mapped[str | None] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    draft_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    draft_revision: Mapped[int] = mapped_column(Integer, default=1)
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    active_analysis_operation_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_operations.id", name="fk_image_set_active_operation", use_alter=True),
    )
    active_planning_operation_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_operations.id", name="fk_image_set_active_planning", use_alter=True),
    )
    latest_analysis_id: Mapped[str | None] = mapped_column(
        ForeignKey("image_set_analyses.id", name="fk_image_set_latest_analysis", use_alter=True),
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)


class ImageSetAsset(Base, Record):
    __tablename__ = "image_set_assets"
    __table_args__ = (
        CheckConstraint("position >= 0 AND position < 6", name="ck_image_set_asset_position"),
        CheckConstraint("width > 0 AND height > 0 AND byte_size > 0", name="ck_image_set_asset_size"),
        CheckConstraint(
            "(processed_byte_size IS NULL OR processed_byte_size > 0) AND "
            "(original_width IS NULL OR original_width > 0) AND (original_height IS NULL OR original_height > 0)",
            name="ck_image_set_asset_processing",
        ),
        Index(
            "uq_image_set_active_position",
            "image_set_id",
            "position",
            unique=True,
            postgresql_where=text("active"),
            sqlite_where=text("active = 1"),
        ),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    original_path: Mapped[str] = mapped_column(Text, unique=True)
    original_sha256: Mapped[str] = mapped_column(String(64))
    normalized_path: Mapped[str] = mapped_column(Text, unique=True)
    normalized_sha256: Mapped[str] = mapped_column(String(64))
    mime_type: Mapped[str] = mapped_column(String(80))
    byte_size: Mapped[int] = mapped_column(Integer)
    processed_byte_size: Mapped[int | None] = mapped_column(Integer)
    original_width: Mapped[int | None] = mapped_column(Integer)
    original_height: Mapped[int | None] = mapped_column(Integer)
    resized: Mapped[bool | None] = mapped_column(Boolean)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    position: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ImageSetAnalysis(Base, Record):
    __tablename__ = "image_set_analyses"
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    operation_id: Mapped[str] = mapped_column(ForeignKey("execution_operations.id", ondelete="RESTRICT"), unique=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("execution_artifacts.id", ondelete="RESTRICT"), unique=True)
    input_revision: Mapped[int] = mapped_column(Integer)
    input_hash: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON)


class ImageSetPlanVersion(Base, Record):
    __tablename__ = "image_set_plan_versions"
    __table_args__ = (
        UniqueConstraint("id", "image_set_id", "language", name="uq_image_set_plan_owner_language"),
        ForeignKeyConstraint(
            ["parent_version_id", "image_set_id", "language"],
            ["image_set_plan_versions.id", "image_set_plan_versions.image_set_id", "image_set_plan_versions.language"],
            name="fk_image_set_plan_parent", ondelete="RESTRICT",
        ),
        CheckConstraint("language IN ('zh','ms','id','fil')", name="ck_image_set_plan_language"),
        CheckConstraint("input_revision > 0 AND schema_version > 0", name="ck_image_set_plan_versions"),
        CheckConstraint(
            "(source='manual' AND operation_id IS NULL AND artifact_id IS NULL) OR "
            "(source='ai' AND operation_id IS NOT NULL AND artifact_id IS NOT NULL)",
            name="ck_image_set_plan_source",
        ),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    language: Mapped[str] = mapped_column(String(8))
    parent_version_id: Mapped[str | None] = mapped_column(String(36))
    source: Mapped[str] = mapped_column(String(16))
    operation_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_operations.id", ondelete="RESTRICT"), unique=True,
    )
    artifact_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_artifacts.id", ondelete="RESTRICT"), unique=True,
    )
    input_revision: Mapped[int] = mapped_column(Integer)
    input_hash: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    document_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    suggestions_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class ImageSetPlanHead(Base):
    __tablename__ = "image_set_plan_heads"
    __table_args__ = (
        ForeignKeyConstraint(
            ["version_id", "image_set_id", "language"],
            ["image_set_plan_versions.id", "image_set_plan_versions.image_set_id", "image_set_plan_versions.language"],
            name="fk_image_set_plan_head", ondelete="RESTRICT",
        ),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), primary_key=True)
    language: Mapped[str] = mapped_column(String(8), primary_key=True)
    version_id: Mapped[str] = mapped_column(String(36))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
