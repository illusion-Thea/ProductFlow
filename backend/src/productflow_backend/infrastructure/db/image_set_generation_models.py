"""Independent image-set positions and accepted rounds; never formal production batches."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.base import Base, Record


class ImageSetItem(Base, Record):
    __tablename__ = "image_set_items"
    __table_args__ = (
        UniqueConstraint("image_set_id", "kind", "number", name="uq_image_set_item_position"),
        UniqueConstraint("id", "image_set_id", name="uq_image_set_item_owner"),
        CheckConstraint("kind IN ('selling','scene','white','detail') AND number BETWEEN 1 AND 10",
                        name="ck_image_set_item_position"),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    number: Mapped[int] = mapped_column(Integer)


class ImageSetGeneration(Base, Record):
    __tablename__ = "image_set_generations"
    __table_args__ = (
        UniqueConstraint("id", "image_set_id", name="uq_image_set_generation_owner"),
        UniqueConstraint("id", "image_set_id", "context_id", "language", name="uq_is_generation_context"),
        ForeignKeyConstraint(["context_id", "image_set_id", "language"],
                             ["image_set_workflow_contexts.id", "image_set_workflow_contexts.image_set_id",
                              "image_set_workflow_contexts.language"], name="fk_is_generation_context",
                             ondelete="RESTRICT", use_alter=True),
        CheckConstraint("(workflow_mode='planned' AND plan_version_id IS NOT NULL AND context_id IS NULL) OR "
                        "(workflow_mode='reference_guided' AND plan_version_id IS NULL AND context_id IS NOT NULL)",
                        name="ck_is_generation_source"),
        ForeignKeyConstraint(
            ["plan_version_id", "image_set_id", "language"],
            ["image_set_plan_versions.id", "image_set_plan_versions.image_set_id", "image_set_plan_versions.language"],
            name="fk_image_set_generation_plan", ondelete="RESTRICT",
        ),
        CheckConstraint("state IN ('active','finished','cancelled')", name="ck_image_set_generation_state"),
        CheckConstraint("(kind = 'whole' AND source_composite_id IS NULL) OR "
                        "(kind = 'single_revision' AND source_composite_id IS NOT NULL)",
                        name="ck_image_set_generation_kind"),
        CheckConstraint("row_version > 0 AND status_version > 0", name="ck_image_set_generation_versions"),
        CheckConstraint("confirmation_mode IN ('all','per_slot')", name="ck_image_set_confirmation_mode"),
        Index("uq_image_set_active_generation", "image_set_id", unique=True,
              postgresql_where=text("state = 'active'"), sqlite_where=text("state = 'active'")),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    plan_version_id: Mapped[str | None] = mapped_column(String(36))
    workflow_mode: Mapped[str] = mapped_column(String(24), default="planned", server_default="planned")
    context_id: Mapped[str | None] = mapped_column(String(36))
    language: Mapped[str] = mapped_column(String(8))
    confirmation_mode: Mapped[str] = mapped_column(String(16), default="all", server_default="all")
    kind: Mapped[str] = mapped_column(String(16), default="whole", server_default="whole")
    source_composite_id: Mapped[str | None] = mapped_column(ForeignKey(
        "composite_versions.id", ondelete="RESTRICT", name="fk_image_set_generation_source", use_alter=True,
    ))
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    input_hash: Mapped[str] = mapped_column(String(64))
    accepted_by_label: Mapped[str] = mapped_column(String(160))
    state: Mapped[str] = mapped_column(String(16), default="active")
    row_version: Mapped[int] = mapped_column(Integer, default=1)
    status_version: Mapped[int] = mapped_column(Integer, default=1)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImageSetGenerationItem(Base, Record):
    __tablename__ = "image_set_generation_items"
    __table_args__ = (
        UniqueConstraint("generation_id", "item_id", name="uq_image_set_generation_position"),
        ForeignKeyConstraint(["generation_id", "image_set_id", "context_id", "language"],
                             ["image_set_generations.id", "image_set_generations.image_set_id",
                              "image_set_generations.context_id", "image_set_generations.language"],
                             name="fk_is_position_context", ondelete="RESTRICT"),
        ForeignKeyConstraint(["confirmed_prompt_version_id", "context_id", "image_set_id", "item_id", "language"],
                             [f"image_set_slot_prompt_versions.{c}" for c in
                              ("id", "context_id", "image_set_id", "item_id", "language")],
                             name="fk_is_position_prompt", ondelete="RESTRICT", use_alter=True),
        CheckConstraint("(context_id IS NULL AND language IS NULL AND confirmed_prompt_version_id IS NULL) OR "
                        "(context_id IS NOT NULL AND language IS NOT NULL "
                        "AND (latest_operation_id IS NULL OR confirmed_prompt_version_id IS NOT NULL))",
                        name="ck_is_position_prompt_source"),
        UniqueConstraint("id", "image_set_id", "item_id", "generation_id", name="uq_image_set_generation_item_owner"),
        ForeignKeyConstraint(["generation_id", "image_set_id"],
                             ["image_set_generations.id", "image_set_generations.image_set_id"],
                             name="fk_image_set_generation_item_round", ondelete="RESTRICT"),
        ForeignKeyConstraint(["item_id", "image_set_id"], ["image_set_items.id", "image_set_items.image_set_id"],
                             name="fk_image_set_generation_item_position", ondelete="RESTRICT"),
        CheckConstraint("row_version > 0", name="ck_image_set_position_version"),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    generation_id: Mapped[str] = mapped_column(String(36), index=True)
    context_id: Mapped[str | None] = mapped_column(String(36))
    language: Mapped[str | None] = mapped_column(String(8))
    confirmed_prompt_version_id: Mapped[str | None] = mapped_column(String(36))
    item_id: Mapped[str] = mapped_column(String(36))
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    input_hash: Mapped[str] = mapped_column(String(64))
    row_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    latest_operation_id: Mapped[str | None] = mapped_column(
        ForeignKey("execution_operations.id", name="fk_image_set_item_operation", use_alter=True),
    )


class CompositeDownloadEvent(Base, Record):
    __tablename__ = "composite_download_events"
    __table_args__ = (
        CheckConstraint("export_variant_id IS NULL OR transfer_id IS NOT NULL", name="ck_download_export_transfer"),
        Index("uq_download_original_transfer", "transfer_id", "composite_id", unique=True,
              postgresql_where=text("export_variant_id IS NULL"), sqlite_where=text("export_variant_id IS NULL")),
        Index("uq_download_export_transfer", "transfer_id", "export_variant_id", unique=True,
              postgresql_where=text("export_variant_id IS NOT NULL"),
              sqlite_where=text("export_variant_id IS NOT NULL")),
    )
    composite_id: Mapped[str] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"), index=True)
    export_variant_id: Mapped[str | None] = mapped_column(
        ForeignKey("image_set_export_variants.id", ondelete="RESTRICT", name="fk_download_export_variant"),
    )
    transfer_id: Mapped[str | None] = mapped_column(String(36))
    actor_label: Mapped[str] = mapped_column(String(160))
    sha256: Mapped[str] = mapped_column(String(64))
    byte_size: Mapped[int] = mapped_column(Integer)


class CompositeDownloadState(Base):
    __tablename__ = "composite_download_states"
    composite_id: Mapped[str] = mapped_column(
        ForeignKey("composite_versions.id", ondelete="RESTRICT"), primary_key=True,
    )
    first_event_id: Mapped[str] = mapped_column(ForeignKey("composite_download_events.id", ondelete="RESTRICT"))
    first_completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
