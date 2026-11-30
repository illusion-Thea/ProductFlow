from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.base import Base, Record


class FontVersion(Base, Record):
    __tablename__ = "font_versions"
    __table_args__ = (UniqueConstraint("sha256", "face_index", name="uq_font_bytes_face"),)
    storage_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    byte_size: Mapped[int] = mapped_column(Integer)
    face_index: Mapped[int] = mapped_column(Integer, default=0)
    format: Mapped[str] = mapped_column(String(16))
    source_ref: Mapped[str] = mapped_column(String(255))


class CompositionTemplateVersion(Base, Record):
    __tablename__ = "composition_template_versions"
    __table_args__ = (UniqueConstraint("template_key", "version", name="uq_composition_template_version"),)
    template_key: Mapped[str] = mapped_column(String(80))
    version: Mapped[int] = mapped_column(Integer)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    font_version_id: Mapped[str] = mapped_column(ForeignKey("font_versions.id", ondelete="RESTRICT"))
    defaults_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    parameter_schema_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))


class TextLayerVersion(Base, Record):
    __tablename__ = "text_layer_versions"
    __table_args__ = (
        CheckConstraint("content_language IN ('zh-CN','ms-MY','id-ID','fil-PH')", name="ck_layer_language"),
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("production_tasks.id", ondelete="RESTRICT"))
    item_id: Mapped[str] = mapped_column(ForeignKey("production_items.id", ondelete="RESTRICT"))
    slot_plan_id: Mapped[str] = mapped_column(ForeignKey("slot_plans.id", ondelete="RESTRICT"))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("text_layer_versions.id", ondelete="RESTRICT"))
    content_language: Mapped[str] = mapped_column(String(16))
    source_copy_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    printable_blocks_json: Mapped[list[dict[str, str]]] = mapped_column(JSON)
    content_sha256: Mapped[str] = mapped_column(String(64))
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_by_label: Mapped[str] = mapped_column(String(160))


class LayoutVersion(Base, Record):
    __tablename__ = "layout_versions"
    task_id: Mapped[str] = mapped_column(ForeignKey("production_tasks.id", ondelete="RESTRICT"))
    item_id: Mapped[str] = mapped_column(ForeignKey("production_items.id", ondelete="RESTRICT"))
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("layout_versions.id", ondelete="RESTRICT"))
    template_version_id: Mapped[str] = mapped_column(
        ForeignKey("composition_template_versions.id", ondelete="RESTRICT")
    )
    output_spec_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    resolved_params_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    renderer_config_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))


class CompositionDraft(Base, Record):
    __tablename__ = "composition_drafts"
    task_id: Mapped[str] = mapped_column(ForeignKey("production_tasks.id", ondelete="RESTRICT"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("production_items.id", ondelete="RESTRICT"), index=True)
    base_artifact_id: Mapped[str] = mapped_column(ForeignKey("execution_artifacts.id", ondelete="RESTRICT"))
    parent_composite_id: Mapped[str | None] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"))
    copy_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    content_language: Mapped[str] = mapped_column(String(16))
    template_version_id: Mapped[str] = mapped_column(
        ForeignKey("composition_template_versions.id", ondelete="RESTRICT")
    )
    params_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    preflight_input_sha256: Mapped[str | None] = mapped_column(String(64))
    preflight_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    accepted_operation_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_operations.id", ondelete="RESTRICT")
    )


class CompositeVersion(Base, Record):
    __tablename__ = "composite_versions"
    __table_args__ = (
        UniqueConstraint("item_id", "version_no", name="uq_item_composite_version"),
        Index(
            "uq_original_composite_attempt",
            "execution_attempt_id",
            unique=True,
            postgresql_where=text("is_original_composite"),
            sqlite_where=text("is_original_composite = 1"),
        ),
    )
    task_id: Mapped[str] = mapped_column(ForeignKey("production_tasks.id", ondelete="RESTRICT"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("production_items.id", ondelete="RESTRICT"))
    artifact_id: Mapped[str] = mapped_column(ForeignKey("execution_artifacts.id", ondelete="RESTRICT"), unique=True)
    base_artifact_id: Mapped[str] = mapped_column(ForeignKey("execution_artifacts.id", ondelete="RESTRICT"))
    text_layer_version_id: Mapped[str] = mapped_column(ForeignKey("text_layer_versions.id", ondelete="RESTRICT"))
    layout_version_id: Mapped[str] = mapped_column(ForeignKey("layout_versions.id", ondelete="RESTRICT"))
    parent_composite_id: Mapped[str | None] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"))
    execution_attempt_id: Mapped[str] = mapped_column(ForeignKey("execution_attempts.id", ondelete="RESTRICT"))
    origin_base_attempt_id: Mapped[str] = mapped_column(ForeignKey("execution_attempts.id", ondelete="RESTRICT"))
    source_plan_id: Mapped[str] = mapped_column(ForeignKey("plan_snapshots.id", ondelete="RESTRICT"))
    input_sha256: Mapped[str] = mapped_column(String(64))
    output_sha256: Mapped[str] = mapped_column(String(64))
    version_no: Mapped[int] = mapped_column(Integer)
    is_original_composite: Mapped[bool] = mapped_column(Boolean, default=False)
    layout_report_json: Mapped[dict[str, Any]] = mapped_column(JSON)
