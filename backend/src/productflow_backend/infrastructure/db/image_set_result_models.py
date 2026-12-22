"""Image revision drafts and audited per-version feedback / per-round selections."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.base import Base, Record, utcnow

FEEDBACK_VALUES = "('undecided','adopted','discarded')"


class ImageSetImageRevisionDraft(Base, Record):
    __tablename__ = "image_set_image_revision_drafts"
    __table_args__ = (
        CheckConstraint("row_version > 0", name="ck_image_set_image_revision_version"),
        UniqueConstraint("id", "context_id", "image_set_id", "image_set_item_id", name="uq_is_revision_workflow"),
        ForeignKeyConstraint(["context_id", "image_set_id"],
                             ["image_set_workflow_contexts.id", "image_set_workflow_contexts.image_set_id"],
                             name="fk_is_revision_context", ondelete="RESTRICT", use_alter=True),
        ForeignKeyConstraint(["image_set_item_id", "image_set_id"],
                             ["image_set_items.id", "image_set_items.image_set_id"],
                             name="fk_is_revision_item", ondelete="RESTRICT"),
        ForeignKeyConstraint(["selected_prompt_version_id", "id"],
                             ["image_set_slot_prompt_versions.id", "image_set_slot_prompt_versions.revision_draft_id"],
                             name="fk_is_revision_prompt", ondelete="RESTRICT", use_alter=True),
        CheckConstraint("(context_id IS NULL AND image_set_item_id IS NULL AND selected_prompt_version_id IS NULL) OR "
                        "(context_id IS NOT NULL AND image_set_item_id IS NOT NULL)", name="ck_is_revision_workflow"),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    source_composite_id: Mapped[str] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"))
    context_id: Mapped[str | None] = mapped_column(String(36))
    image_set_item_id: Mapped[str | None] = mapped_column(String(36))
    natural_language_feedback: Mapped[str] = mapped_column(Text, default="", server_default="")
    selected_prompt_version_id: Mapped[str | None] = mapped_column(String(36))
    preflight_input_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    prompt: Mapped[str] = mapped_column(Text)
    copy_override: Mapped[str | None] = mapped_column(Text)
    selected_asset_ids_json: Mapped[list[str]] = mapped_column(JSON)
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    preflight_input_sha256: Mapped[str | None] = mapped_column(String(64))
    preflight_result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    accepted_operation_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_operations.id", ondelete="RESTRICT"), unique=True,
    )


class ImageSetFeedbackEvent(Base, Record):
    __tablename__ = "image_set_feedback_events"
    __table_args__ = (
        UniqueConstraint("composite_id", "revision", name="uq_image_set_feedback_revision"),
        CheckConstraint("revision > 0", name="ck_image_set_feedback_event_revision"),
        CheckConstraint(f"feedback IN {FEEDBACK_VALUES} AND previous_feedback IN {FEEDBACK_VALUES}",
                        name="ck_image_set_feedback_event_values"),
    )
    composite_id: Mapped[str] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    previous_feedback: Mapped[str] = mapped_column(String(16))
    feedback: Mapped[str] = mapped_column(String(16))
    actor_label: Mapped[str] = mapped_column(String(160))
    reason: Mapped[str | None] = mapped_column(Text)


class ImageSetFeedbackState(Base):
    __tablename__ = "image_set_feedback_states"
    __table_args__ = (
        CheckConstraint("row_version > 0", name="ck_image_set_feedback_state_revision"),
        CheckConstraint(f"feedback IN {FEEDBACK_VALUES}", name="ck_image_set_feedback_state_value"),
    )
    composite_id: Mapped[str] = mapped_column(
        ForeignKey("composite_versions.id", ondelete="RESTRICT"), primary_key=True,
    )
    feedback: Mapped[str] = mapped_column(String(16))
    row_version: Mapped[int] = mapped_column(Integer)
    last_event_id: Mapped[str] = mapped_column(
        ForeignKey("image_set_feedback_events.id", ondelete="RESTRICT"), unique=True,
    )
    actor_label: Mapped[str] = mapped_column(String(160))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ImageSetSelectionEvent(Base, Record):
    __tablename__ = "image_set_selection_events"
    __table_args__ = (
        UniqueConstraint("generation_item_id", "revision", name="uq_image_set_selection_revision"),
        CheckConstraint("revision > 0", name="ck_image_set_selection_event_revision"),
    )
    generation_item_id: Mapped[str] = mapped_column(
        ForeignKey("image_set_generation_items.id", ondelete="RESTRICT"), index=True,
    )
    revision: Mapped[int] = mapped_column(Integer)
    previous_composite_id: Mapped[str | None] = mapped_column(
        ForeignKey("composite_versions.id", ondelete="RESTRICT"),
    )
    composite_id: Mapped[str | None] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"))
    actor_label: Mapped[str] = mapped_column(String(160))
    reason: Mapped[str | None] = mapped_column(Text)


class ImageSetSelectionState(Base):
    __tablename__ = "image_set_selection_states"
    __table_args__ = (
        CheckConstraint("row_version > 0", name="ck_image_set_selection_state_revision"),
    )
    generation_item_id: Mapped[str] = mapped_column(
        ForeignKey("image_set_generation_items.id", ondelete="RESTRICT"), primary_key=True,
    )
    composite_id: Mapped[str | None] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"))
    row_version: Mapped[int] = mapped_column(Integer)
    last_event_id: Mapped[str] = mapped_column(
        ForeignKey("image_set_selection_events.id", ondelete="RESTRICT"), unique=True,
    )
    actor_label: Mapped[str] = mapped_column(String(160))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
