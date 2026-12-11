"""Immutable workflow sources and per-context drafts; no new execution entry point."""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.base import Base, Record


class ImageSetWorkflowContext(Base, Record):
    __tablename__ = "image_set_workflow_contexts"
    __table_args__ = (
        UniqueConstraint("id", "image_set_id", name="uq_is_workflow_context_root"),
        UniqueConstraint("id", "image_set_id", "language", name="uq_is_workflow_context_owner"),
        CheckConstraint("language IN ('zh','ms','id','fil')", name="ck_is_workflow_context_language"),
        CheckConstraint("source_draft_revision > 0 AND source_root_version > 0", name="ck_is_workflow_context_version"),
        CheckConstraint("length(input_hash)=64", name="ck_is_workflow_context_hash"),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    language: Mapped[str] = mapped_column(String(8))
    source_draft_revision: Mapped[int] = mapped_column(Integer)
    source_root_version: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    input_hash: Mapped[str] = mapped_column(String(64))


class ImageSetReferenceAsset(Base, Record):
    __tablename__ = "image_set_reference_assets"
    __table_args__ = (
        UniqueConstraint("id", "image_set_id", name="uq_is_reference_owner"),
        CheckConstraint("width > 0 AND height > 0 AND byte_size > 0", name="ck_is_reference_dimensions"),
        CheckConstraint("length(sha256)=64 AND length(original_sha256)=64", name="ck_is_reference_hash"),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    original_filename: Mapped[str] = mapped_column(Text)
    storage_path: Mapped[str] = mapped_column(Text)
    mime_type: Mapped[str] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))
    original_sha256: Mapped[str] = mapped_column(String(64))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    byte_size: Mapped[int] = mapped_column(Integer)


class ImageSetSlotDraft(Base, Record):
    __tablename__ = "image_set_slot_drafts"
    __table_args__ = (
        UniqueConstraint("context_id", "item_id", name="uq_is_slot_draft_context_item"),
        UniqueConstraint("id", "context_id", "image_set_id", "item_id", name="uq_is_slot_draft_scope"),
        UniqueConstraint("id", "context_id", "image_set_id", "item_id", "language", name="uq_is_slot_draft_owner"),
        ForeignKeyConstraint(
            ["context_id", "image_set_id", "language"],
            [
                "image_set_workflow_contexts.id",
                "image_set_workflow_contexts.image_set_id",
                "image_set_workflow_contexts.language",
            ],
            name="fk_is_draft_context",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["item_id", "image_set_id"],
            ["image_set_items.id", "image_set_items.image_set_id"],
            name="fk_is_draft_item",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["reference_asset_id", "image_set_id"],
            ["image_set_reference_assets.id", "image_set_reference_assets.image_set_id"],
            name="fk_is_draft_reference",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["selected_prompt_version_id", "id"],
            ["image_set_slot_prompt_versions.id", "image_set_slot_prompt_versions.slot_draft_id"],
            name="fk_is_draft_selected_prompt",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        ForeignKeyConstraint(
            ["confirmed_prompt_version_id", "id"],
            ["image_set_slot_prompt_versions.id", "image_set_slot_prompt_versions.slot_draft_id"],
            name="fk_is_draft_confirmed_prompt",
            ondelete="RESTRICT",
            use_alter=True,
        ),
        CheckConstraint("row_version > 0 AND length(input_hash)=64", name="ck_is_slot_draft_version"),
        CheckConstraint(
            "confirmed_prompt_version_id IS NULL OR (selected_prompt_version_id IS NOT NULL "
            "AND confirmed_prompt_version_id=selected_prompt_version_id)",
            name="ck_is_slot_confirmation",
        ),
    )
    image_set_id: Mapped[str] = mapped_column(String(36), index=True)
    context_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(36))
    language: Mapped[str] = mapped_column(String(8))
    reference_asset_id: Mapped[str | None] = mapped_column(String(36))
    copy_text: Mapped[str] = mapped_column(Text, default="", server_default="")
    visual_prompt: Mapped[str] = mapped_column(Text, default="", server_default="")
    input_hash: Mapped[str] = mapped_column(String(64))
    row_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    selected_prompt_version_id: Mapped[str | None] = mapped_column(String(36))
    confirmed_prompt_version_id: Mapped[str | None] = mapped_column(String(36))


class ImageSetSlotPromptVersion(Base, Record):
    __tablename__ = "image_set_slot_prompt_versions"
    __table_args__ = (
        UniqueConstraint("id", "slot_draft_id", name="uq_is_prompt_draft"),
        UniqueConstraint("id", "revision_draft_id", name="uq_is_prompt_revision"),
        UniqueConstraint("id", "context_id", "image_set_id", "item_id", "language", name="uq_is_prompt_owner"),
        ForeignKeyConstraint(
            ["slot_draft_id", "context_id", "image_set_id", "item_id", "language"],
            [f"image_set_slot_drafts.{c}" for c in ("id", "context_id", "image_set_id", "item_id", "language")],
            name="fk_is_prompt_draft",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["reference_asset_id", "image_set_id"],
            ["image_set_reference_assets.id", "image_set_reference_assets.image_set_id"],
            name="fk_is_prompt_reference",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_prompt_version_id", "context_id", "image_set_id", "item_id", "language"],
            [
                f"image_set_slot_prompt_versions.{c}"
                for c in ("id", "context_id", "image_set_id", "item_id", "language")
            ],
            name="fk_is_prompt_parent",
            ondelete="RESTRICT",
        ),
        CheckConstraint("source IN ('manual','reference_analysis','prompt_rewrite')", name="ck_is_prompt_source"),
        CheckConstraint(
            "(source='manual' AND operation_id IS NULL AND attempt_id IS NULL) OR "
            "(source<>'manual' AND operation_id IS NOT NULL AND attempt_id IS NOT NULL)",
            name="ck_is_prompt_execution",
        ),
        CheckConstraint("source<>'prompt_rewrite' OR revision_draft_id IS NOT NULL", name="ck_is_prompt_rewrite"),
        CheckConstraint(
            "source<>'reference_analysis' OR (reference_asset_id IS NOT NULL AND revision_draft_id IS NULL)",
            name="ck_is_prompt_analysis",
        ),
        CheckConstraint("length(input_hash)=64 AND length(rules_sha256)=64", name="ck_is_prompt_hash"),
    )
    image_set_id: Mapped[str] = mapped_column(String(36), index=True)
    context_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(36))
    language: Mapped[str] = mapped_column(String(8))
    slot_draft_id: Mapped[str] = mapped_column(String(36))
    revision_draft_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "image_set_image_revision_drafts.id", ondelete="RESTRICT", use_alter=True, name="fk_is_prompt_revision"
        )
    )
    reference_asset_id: Mapped[str | None] = mapped_column(String(36))
    source_prompt_version_id: Mapped[str | None] = mapped_column(String(36))
    source: Mapped[str] = mapped_column(String(24))
    copy_text: Mapped[str] = mapped_column(Text)
    visual_prompt: Mapped[str] = mapped_column(Text)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    input_hash: Mapped[str] = mapped_column(String(64))
    rules_version: Mapped[str] = mapped_column(String(100))
    rules_sha256: Mapped[str] = mapped_column(String(64))
    operation_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_operations.id", ondelete="RESTRICT"), unique=True
    )
    attempt_id: Mapped[str | None] = mapped_column(ForeignKey("execution_attempts.id", ondelete="RESTRICT"))


class ImageSetResultReview(Base, Record):
    __tablename__ = "image_set_result_reviews"
    __table_args__ = (
        ForeignKeyConstraint(
            ["context_id", "image_set_id", "language"],
            [
                "image_set_workflow_contexts.id",
                "image_set_workflow_contexts.image_set_id",
                "image_set_workflow_contexts.language",
            ],
            name="fk_is_review_context",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["item_id", "image_set_id"],
            ["image_set_items.id", "image_set_items.image_set_id"],
            name="fk_is_review_item",
            ondelete="RESTRICT",
        ),
        CheckConstraint("length(input_hash)=64 AND length(rules_sha256)=64", name="ck_is_review_hash"),
    )
    image_set_id: Mapped[str] = mapped_column(String(36), index=True)
    context_id: Mapped[str] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(36))
    language: Mapped[str] = mapped_column(String(8))
    composite_id: Mapped[str] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"), index=True)
    operation_id: Mapped[str] = mapped_column(ForeignKey("execution_operations.id", ondelete="RESTRICT"), unique=True)
    attempt_id: Mapped[str] = mapped_column(ForeignKey("execution_attempts.id", ondelete="RESTRICT"))
    report_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    input_hash: Mapped[str] = mapped_column(String(64))
    rules_version: Mapped[str] = mapped_column(String(100))
    rules_sha256: Mapped[str] = mapped_column(String(64))
