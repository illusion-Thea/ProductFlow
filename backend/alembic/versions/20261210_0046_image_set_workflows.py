"""Reference-guided slot sources, immutable versions and scoped text operations."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261210_0046"
down_revision = "20261204_0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "image_set_generations",
        sa.Column("workflow_mode", sa.String(length=24), server_default="planned", nullable=False),
    )
    op.add_column("image_set_generations", sa.Column("context_id", sa.String(length=36), nullable=True))
    op.add_column("image_set_generation_items", sa.Column("context_id", sa.String(length=36), nullable=True))
    op.add_column("image_set_generation_items", sa.Column("language", sa.String(length=8), nullable=True))
    op.add_column(
        "image_set_generation_items", sa.Column("confirmed_prompt_version_id", sa.String(length=36), nullable=True)
    )
    op.add_column("image_set_image_revision_drafts", sa.Column("context_id", sa.String(length=36), nullable=True))
    op.add_column(
        "image_set_image_revision_drafts", sa.Column("image_set_item_id", sa.String(length=36), nullable=True)
    )
    op.add_column(
        "image_set_image_revision_drafts",
        sa.Column("natural_language_feedback", sa.Text(), server_default="", nullable=False),
    )
    op.add_column(
        "image_set_image_revision_drafts", sa.Column("selected_prompt_version_id", sa.String(length=36), nullable=True)
    )
    op.add_column(
        "image_set_image_revision_drafts", sa.Column("preflight_input_summary_json", sa.JSON(), nullable=True)
    )
    op.add_column("execution_operations", sa.Column("image_set_workflow_task", sa.String(length=32), nullable=True))
    op.add_column("execution_operations", sa.Column("image_set_context_id", sa.String(length=36), nullable=True))
    op.add_column("execution_operations", sa.Column("image_set_slot_draft_id", sa.String(length=36), nullable=True))
    op.add_column("execution_operations", sa.Column("image_set_revision_draft_id", sa.String(length=36), nullable=True))
    op.add_column(
        "execution_operations", sa.Column("image_set_review_composite_id", sa.String(length=36), nullable=True)
    )
    op.create_table(
        "image_set_workflow_contexts",
        sa.Column("image_set_id", sa.String(length=36), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("source_draft_revision", sa.Integer(), nullable=False),
        sa.Column("source_root_version", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("language IN ('zh','ms','id','fil')", name="ck_is_workflow_context_language"),
        sa.CheckConstraint("length(input_hash)=64", name="ck_is_workflow_context_hash"),
        sa.CheckConstraint(
            "source_draft_revision > 0 AND source_root_version > 0", name="ck_is_workflow_context_version"
        ),
        sa.ForeignKeyConstraint(["image_set_id"], ["image_sets.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "image_set_id", "language", name="uq_is_workflow_context_owner"),
        sa.UniqueConstraint("id", "image_set_id", name="uq_is_workflow_context_root"),
    )
    op.create_index(
        op.f("ix_image_set_workflow_contexts_image_set_id"),
        "image_set_workflow_contexts",
        ["image_set_id"],
        unique=False,
    )
    op.create_table(
        "image_set_reference_assets",
        sa.Column("image_set_id", sa.String(length=36), nullable=False),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.String(length=64), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("original_sha256", sa.String(length=64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(sha256)=64 AND length(original_sha256)=64", name="ck_is_reference_hash"),
        sa.CheckConstraint("width > 0 AND height > 0 AND byte_size > 0", name="ck_is_reference_dimensions"),
        sa.ForeignKeyConstraint(["image_set_id"], ["image_sets.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "image_set_id", name="uq_is_reference_owner"),
    )
    op.create_index(
        op.f("ix_image_set_reference_assets_image_set_id"), "image_set_reference_assets", ["image_set_id"], unique=False
    )
    op.create_table(
        "image_set_slot_drafts",
        sa.Column("image_set_id", sa.String(length=36), nullable=False),
        sa.Column("context_id", sa.String(length=36), nullable=False),
        sa.Column("item_id", sa.String(length=36), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("reference_asset_id", sa.String(length=36), nullable=True),
        sa.Column("copy_text", sa.Text(), server_default="", nullable=False),
        sa.Column("visual_prompt", sa.Text(), server_default="", nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("row_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("selected_prompt_version_id", sa.String(length=36), nullable=True),
        sa.Column("confirmed_prompt_version_id", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "confirmed_prompt_version_id IS NULL OR (selected_prompt_version_id IS NOT NULL AND "
            "confirmed_prompt_version_id=selected_prompt_version_id)",
            name="ck_is_slot_confirmation",
        ),
        sa.CheckConstraint("row_version > 0 AND length(input_hash)=64", name="ck_is_slot_draft_version"),
        sa.ForeignKeyConstraint(
            ["context_id", "image_set_id", "language"],
            [
                "image_set_workflow_contexts.id",
                "image_set_workflow_contexts.image_set_id",
                "image_set_workflow_contexts.language",
            ],
            name="fk_is_draft_context",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["item_id", "image_set_id"],
            ["image_set_items.id", "image_set_items.image_set_id"],
            name="fk_is_draft_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reference_asset_id", "image_set_id"],
            ["image_set_reference_assets.id", "image_set_reference_assets.image_set_id"],
            name="fk_is_draft_reference",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("context_id", "item_id", name="uq_is_slot_draft_context_item"),
        sa.UniqueConstraint("id", "context_id", "image_set_id", "item_id", "language", name="uq_is_slot_draft_owner"),
        sa.UniqueConstraint("id", "context_id", "image_set_id", "item_id", name="uq_is_slot_draft_scope"),
    )
    op.create_index(
        op.f("ix_image_set_slot_drafts_image_set_id"), "image_set_slot_drafts", ["image_set_id"], unique=False
    )
    op.create_table(
        "image_set_slot_prompt_versions",
        sa.Column("image_set_id", sa.String(length=36), nullable=False),
        sa.Column("context_id", sa.String(length=36), nullable=False),
        sa.Column("item_id", sa.String(length=36), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("slot_draft_id", sa.String(length=36), nullable=False),
        sa.Column("revision_draft_id", sa.String(length=36), nullable=True),
        sa.Column("reference_asset_id", sa.String(length=36), nullable=True),
        sa.Column("source_prompt_version_id", sa.String(length=36), nullable=True),
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("copy_text", sa.Text(), nullable=False),
        sa.Column("visual_prompt", sa.Text(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("rules_version", sa.String(length=100), nullable=False),
        sa.Column("rules_sha256", sa.String(length=64), nullable=False),
        sa.Column("operation_id", sa.String(length=36), nullable=True),
        sa.Column("attempt_id", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(source='manual' AND operation_id IS NULL AND attempt_id IS NULL) OR (source<>'manual' AND "
            "operation_id IS NOT NULL AND attempt_id IS NOT NULL)",
            name="ck_is_prompt_execution",
        ),
        sa.CheckConstraint("source IN ('manual','reference_analysis','prompt_rewrite')", name="ck_is_prompt_source"),
        sa.CheckConstraint("source<>'prompt_rewrite' OR revision_draft_id IS NOT NULL", name="ck_is_prompt_rewrite"),
        sa.CheckConstraint(
            "source<>'reference_analysis' OR (reference_asset_id IS NOT NULL AND revision_draft_id IS NULL)",
            name="ck_is_prompt_analysis",
        ),
        sa.CheckConstraint("length(input_hash)=64 AND length(rules_sha256)=64", name="ck_is_prompt_hash"),
        sa.ForeignKeyConstraint(["attempt_id"], ["execution_attempts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["operation_id"], ["execution_operations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["reference_asset_id", "image_set_id"],
            ["image_set_reference_assets.id", "image_set_reference_assets.image_set_id"],
            name="fk_is_prompt_reference",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["slot_draft_id", "context_id", "image_set_id", "item_id", "language"],
            [
                "image_set_slot_drafts.id",
                "image_set_slot_drafts.context_id",
                "image_set_slot_drafts.image_set_id",
                "image_set_slot_drafts.item_id",
                "image_set_slot_drafts.language",
            ],
            name="fk_is_prompt_draft",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_prompt_version_id", "context_id", "image_set_id", "item_id", "language"],
            [
                "image_set_slot_prompt_versions.id",
                "image_set_slot_prompt_versions.context_id",
                "image_set_slot_prompt_versions.image_set_id",
                "image_set_slot_prompt_versions.item_id",
                "image_set_slot_prompt_versions.language",
            ],
            name="fk_is_prompt_parent",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "context_id", "image_set_id", "item_id", "language", name="uq_is_prompt_owner"),
        sa.UniqueConstraint("id", "revision_draft_id", name="uq_is_prompt_revision"),
        sa.UniqueConstraint("id", "slot_draft_id", name="uq_is_prompt_draft"),
        sa.UniqueConstraint("operation_id"),
    )
    op.create_index(
        op.f("ix_image_set_slot_prompt_versions_image_set_id"),
        "image_set_slot_prompt_versions",
        ["image_set_id"],
        unique=False,
    )
    op.create_table(
        "image_set_result_reviews",
        sa.Column("image_set_id", sa.String(length=36), nullable=False),
        sa.Column("context_id", sa.String(length=36), nullable=False),
        sa.Column("item_id", sa.String(length=36), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("composite_id", sa.String(length=36), nullable=False),
        sa.Column("operation_id", sa.String(length=36), nullable=False),
        sa.Column("attempt_id", sa.String(length=36), nullable=False),
        sa.Column("report_json", sa.JSON(), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("rules_version", sa.String(length=100), nullable=False),
        sa.Column("rules_sha256", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(input_hash)=64 AND length(rules_sha256)=64", name="ck_is_review_hash"),
        sa.ForeignKeyConstraint(["attempt_id"], ["execution_attempts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["composite_id"], ["composite_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["context_id", "image_set_id", "language"],
            [
                "image_set_workflow_contexts.id",
                "image_set_workflow_contexts.image_set_id",
                "image_set_workflow_contexts.language",
            ],
            name="fk_is_review_context",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["item_id", "image_set_id"],
            ["image_set_items.id", "image_set_items.image_set_id"],
            name="fk_is_review_item",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["operation_id"], ["execution_operations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("operation_id"),
    )
    op.create_index(
        op.f("ix_image_set_result_reviews_composite_id"), "image_set_result_reviews", ["composite_id"], unique=False
    )
    op.create_index(
        op.f("ix_image_set_result_reviews_image_set_id"), "image_set_result_reviews", ["image_set_id"], unique=False
    )
    with op.batch_alter_table("image_set_generations") as batch:
        batch.alter_column("plan_version_id", existing_type=sa.String(36), nullable=True)
        batch.create_check_constraint(
            "ck_is_generation_source",
            "(workflow_mode='planned' AND plan_version_id IS NOT NULL AND context_id IS NULL) OR "
            "(workflow_mode='reference_guided' AND plan_version_id IS NULL AND context_id IS NOT NULL)",
        )
        batch.create_foreign_key(
            "fk_is_generation_context",
            "image_set_workflow_contexts",
            ["context_id", "image_set_id", "language"],
            ["id", "image_set_id", "language"],
            ondelete="RESTRICT",
        )
        batch.create_unique_constraint("uq_is_generation_context", ["id", "image_set_id", "context_id", "language"])
    with op.batch_alter_table("image_set_generation_items") as batch:
        batch.create_check_constraint(
            "ck_is_position_prompt_source",
            "(context_id IS NULL AND language IS NULL AND confirmed_prompt_version_id IS NULL) OR (context_id "
            "IS NOT NULL AND language IS NOT NULL AND (latest_operation_id IS NULL OR "
            "confirmed_prompt_version_id IS NOT NULL))",
        )
        batch.create_foreign_key(
            "fk_is_position_context",
            "image_set_generations",
            ["generation_id", "image_set_id", "context_id", "language"],
            ["id", "image_set_id", "context_id", "language"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_is_position_prompt",
            "image_set_slot_prompt_versions",
            ["confirmed_prompt_version_id", "context_id", "image_set_id", "item_id", "language"],
            ["id", "context_id", "image_set_id", "item_id", "language"],
            ondelete="RESTRICT",
        )
    with op.batch_alter_table("image_set_image_revision_drafts") as batch:
        batch.create_check_constraint(
            "ck_is_revision_workflow",
            "(context_id IS NULL AND image_set_item_id IS NULL AND selected_prompt_version_id IS NULL) OR "
            "(context_id IS NOT NULL AND image_set_item_id IS NOT NULL)",
        )
        batch.create_foreign_key(
            "fk_is_revision_context",
            "image_set_workflow_contexts",
            ["context_id", "image_set_id"],
            ["id", "image_set_id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_is_revision_item",
            "image_set_items",
            ["image_set_item_id", "image_set_id"],
            ["id", "image_set_id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_is_revision_prompt",
            "image_set_slot_prompt_versions",
            ["selected_prompt_version_id", "id"],
            ["id", "revision_draft_id"],
            ondelete="RESTRICT",
        )
        batch.create_unique_constraint(
            "uq_is_revision_workflow", ["id", "context_id", "image_set_id", "image_set_item_id"]
        )
    with op.batch_alter_table("execution_operations") as batch:
        batch.drop_constraint("ck_image_set_operation_position", type_="check")
        batch.create_check_constraint(
            "ck_image_set_operation_position",
            "(source_kind != 'image_set' AND image_set_item_id IS NULL AND image_set_generation_id IS NULL AND "
            "image_set_generation_item_id IS NULL AND image_set_workflow_task IS NULL AND image_set_context_id "
            "IS NULL AND image_set_slot_draft_id IS NULL AND image_set_revision_draft_id IS NULL AND "
            "image_set_review_composite_id IS NULL) OR (source_kind='image_set' AND (((kind='text' AND "
            "image_set_item_id IS NULL AND image_set_generation_id IS NULL AND image_set_generation_item_id IS "
            "NULL) OR (kind IN ('image','local_composition') AND image_set_item_id IS NOT NULL AND "
            "image_set_generation_id IS NOT NULL AND image_set_generation_item_id IS NOT NULL)) AND "
            "image_set_workflow_task IS NULL AND image_set_context_id IS NULL AND image_set_slot_draft_id IS "
            "NULL AND image_set_revision_draft_id IS NULL AND image_set_review_composite_id IS NULL OR "
            "(kind='text' AND purpose='text' AND image_set_item_id IS NOT NULL AND image_set_context_id IS NOT "
            "NULL AND image_set_generation_id IS NULL AND image_set_generation_item_id IS NULL AND "
            "image_set_workflow_task IS NOT NULL AND ((image_set_workflow_task='reference_analysis' AND "
            "image_set_slot_draft_id IS NOT NULL AND image_set_revision_draft_id IS NULL AND "
            "image_set_review_composite_id IS NULL) OR (image_set_workflow_task='prompt_rewrite' AND "
            "image_set_slot_draft_id IS NOT NULL AND image_set_revision_draft_id IS NOT NULL AND "
            "image_set_review_composite_id IS NULL) OR (image_set_workflow_task='result_review' AND "
            "image_set_slot_draft_id IS NULL AND image_set_revision_draft_id IS NULL AND "
            "image_set_review_composite_id IS NOT NULL)))))",
        )
        batch.create_foreign_key(
            "fk_operation_review_composite",
            "composite_versions",
            ["image_set_review_composite_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_operation_workflow_context",
            "image_set_workflow_contexts",
            ["image_set_context_id", "image_set_id"],
            ["id", "image_set_id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_operation_workflow_draft",
            "image_set_slot_drafts",
            ["image_set_slot_draft_id", "image_set_context_id", "image_set_id", "image_set_item_id"],
            ["id", "context_id", "image_set_id", "item_id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_operation_workflow_item",
            "image_set_items",
            ["image_set_item_id", "image_set_id"],
            ["id", "image_set_id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_operation_workflow_revision",
            "image_set_image_revision_drafts",
            ["image_set_revision_draft_id", "image_set_context_id", "image_set_id", "image_set_item_id"],
            ["id", "context_id", "image_set_id", "image_set_item_id"],
            ondelete="RESTRICT",
        )
    with op.batch_alter_table("image_set_slot_drafts") as batch:
        batch.create_foreign_key(
            "fk_is_draft_confirmed_prompt",
            "image_set_slot_prompt_versions",
            ["confirmed_prompt_version_id", "id"],
            ["id", "slot_draft_id"],
            ondelete="RESTRICT",
        )
        batch.create_foreign_key(
            "fk_is_draft_selected_prompt",
            "image_set_slot_prompt_versions",
            ["selected_prompt_version_id", "id"],
            ["id", "slot_draft_id"],
            ondelete="RESTRICT",
        )
    with op.batch_alter_table("image_set_slot_prompt_versions") as batch:
        batch.create_foreign_key(
            "fk_is_prompt_revision",
            "image_set_image_revision_drafts",
            ["revision_draft_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    op.drop_index("uq_image_set_active_analysis", table_name="execution_operations")
    op.create_index(
        "uq_image_set_active_analysis",
        "execution_operations",
        ["image_set_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'text' AND image_set_workflow_task IS NULL AND state IN ('queued','running')"),
        sqlite_where=sa.text("kind = 'text' AND image_set_workflow_task IS NULL AND state IN ('queued','running')"),
    )
    op.drop_index("uq_image_set_item_active_operation", table_name="execution_operations")
    op.create_index(
        "uq_image_set_item_active_operation",
        "execution_operations",
        ["image_set_item_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('queued','running') AND kind IN ('image','local_composition')"),
        sqlite_where=sa.text("state IN ('queued','running') AND kind IN ('image','local_composition')"),
    )
    op.create_index(
        "uq_is_composite_active_review",
        "execution_operations",
        ["image_set_review_composite_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('queued','running') AND image_set_workflow_task='result_review'"),
        sqlite_where=sa.text("state IN ('queued','running') AND image_set_workflow_task='result_review'"),
    )
    op.create_index(
        "uq_is_slot_active_preparation",
        "execution_operations",
        ["image_set_context_id", "image_set_item_id"],
        unique=True,
        postgresql_where=sa.text(
            "state IN ('queued','running') AND image_set_workflow_task IN ('reference_analysis','prompt_rewrite')"
        ),
        sqlite_where=sa.text(
            "state IN ('queued','running') AND image_set_workflow_task IN ('reference_analysis','prompt_rewrite')"
        ),
    )
    if op.get_bind().dialect.name == "postgresql":
        _guards()


def _guards() -> None:
    op.execute("""
CREATE FUNCTION image_set_workflow_record_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ctx image_set_workflow_contexts; root image_sets; prompt image_set_slot_prompt_versions;
        operation execution_operations; entry jsonb; source composite_versions;
BEGIN
  IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND TG_TABLE_NAME<>'image_set_slot_drafts') THEN
    RAISE EXCEPTION 'image_set_workflow_immutable' USING ERRCODE='23514';
  END IF;
  IF TG_TABLE_NAME='image_set_reference_assets' THEN RETURN NEW; END IF;
  IF TG_TABLE_NAME='image_set_workflow_contexts' THEN
    SELECT * INTO root FROM image_sets WHERE id=NEW.image_set_id FOR UPDATE;
    IF root.row_version IS DISTINCT FROM NEW.source_root_version
      OR root.draft_revision IS DISTINCT FROM NEW.source_draft_revision
      OR NEW.snapshot_json->>'language' IS DISTINCT FROM NEW.language
      OR NEW.snapshot_json->>'source_root_version' IS DISTINCT FROM NEW.source_root_version::text
      OR NEW.snapshot_json->>'source_draft_revision' IS DISTINCT FROM NEW.source_draft_revision::text
      OR NEW.snapshot_json->>'workflow_mode' IS DISTINCT FROM 'reference_guided'
      OR NEW.snapshot_json->>'schema_version' IS DISTINCT FROM '1'
      OR jsonb_typeof(NEW.snapshot_json::jsonb->'product_assets') IS DISTINCT FROM 'array'
      OR jsonb_typeof(NEW.snapshot_json::jsonb->'items') IS DISTINCT FROM 'array' THEN
      RAISE EXCEPTION 'image_set_workflow_context_source' USING ERRCODE='23514';
    END IF;
    IF jsonb_array_length(NEW.snapshot_json::jsonb->'product_assets') NOT BETWEEN 1 AND 6
      OR jsonb_array_length(NEW.snapshot_json::jsonb->'items') NOT BETWEEN 1 AND 10 THEN
      RAISE EXCEPTION 'image_set_workflow_context_sources' USING ERRCODE='23514';
    END IF;
    FOR entry IN SELECT * FROM jsonb_array_elements(NEW.snapshot_json::jsonb->'product_assets') LOOP
      IF NOT EXISTS (SELECT 1 FROM image_set_assets a WHERE a.id=entry->>'asset_id'
        AND a.image_set_id=NEW.image_set_id AND a.active AND a.normalized_sha256=entry->>'sha256') THEN
        RAISE EXCEPTION 'image_set_workflow_evidence_owner' USING ERRCODE='23514';
      END IF;
    END LOOP;
    IF (SELECT count(DISTINCT e->>'asset_id') FROM jsonb_array_elements(NEW.snapshot_json::jsonb->'product_assets') e)
        <> jsonb_array_length(NEW.snapshot_json::jsonb->'product_assets') THEN
      RAISE EXCEPTION 'image_set_workflow_duplicate_evidence' USING ERRCODE='23514';
    END IF;
    FOR entry IN SELECT * FROM jsonb_array_elements(NEW.snapshot_json::jsonb->'items') LOOP
      IF NOT EXISTS (SELECT 1 FROM image_set_items i WHERE i.id=entry->>'item_id'
        AND i.image_set_id=NEW.image_set_id AND i.kind=entry->>'kind' AND i.number::text=entry->>'number')
        OR NOT coalesce((entry->>'width')::integer BETWEEN 512 AND 8192
                        AND (entry->>'height')::integer BETWEEN 512 AND 8192
                        AND (entry->>'width')::integer % 16=0 AND (entry->>'height')::integer % 16=0, false) THEN
        RAISE EXCEPTION 'image_set_workflow_slot_owner' USING ERRCODE='23514';
      END IF;
    END LOOP;
    IF (SELECT count(DISTINCT e->>'item_id') FROM jsonb_array_elements(NEW.snapshot_json::jsonb->'items') e)
        <> jsonb_array_length(NEW.snapshot_json::jsonb->'items') THEN
      RAISE EXCEPTION 'image_set_workflow_duplicate_slot' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO ctx FROM image_set_workflow_contexts WHERE id=NEW.context_id;
  IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(ctx.snapshot_json::jsonb->'items') e
    WHERE e->>'item_id'=NEW.item_id) THEN
    RAISE EXCEPTION 'image_set_workflow_context_slot' USING ERRCODE='23514';
  END IF;
  IF TG_TABLE_NAME='image_set_slot_drafts' THEN
    IF TG_OP='UPDATE' AND (
      (to_jsonb(NEW)-ARRAY['copy_text','visual_prompt','reference_asset_id','selected_prompt_version_id',
                          'confirmed_prompt_version_id','input_hash','row_version'])
      IS DISTINCT FROM
      (to_jsonb(OLD)-ARRAY['copy_text','visual_prompt','reference_asset_id','selected_prompt_version_id',
                          'confirmed_prompt_version_id','input_hash','row_version'])
      OR NEW.row_version<>OLD.row_version+1) THEN
      RAISE EXCEPTION 'image_set_slot_draft_identity' USING ERRCODE='23514';
    END IF;
    IF NEW.confirmed_prompt_version_id IS NOT NULL THEN
      SELECT * INTO prompt FROM image_set_slot_prompt_versions WHERE id=NEW.confirmed_prompt_version_id;
      IF prompt.input_hash IS DISTINCT FROM NEW.input_hash
        OR prompt.reference_asset_id IS DISTINCT FROM NEW.reference_asset_id
        OR prompt.copy_text IS DISTINCT FROM NEW.copy_text
        OR prompt.visual_prompt IS DISTINCT FROM NEW.visual_prompt
        OR prompt.revision_draft_id IS NOT NULL THEN
        RAISE EXCEPTION 'image_set_slot_confirmation_stale' USING ERRCODE='23514';
      END IF;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_TABLE_NAME='image_set_slot_prompt_versions' THEN
    IF NEW.revision_draft_id IS NOT NULL AND NOT EXISTS (
      SELECT 1 FROM image_set_image_revision_drafts d WHERE d.id=NEW.revision_draft_id
        AND d.context_id=NEW.context_id AND d.image_set_id=NEW.image_set_id AND d.image_set_item_id=NEW.item_id) THEN
      RAISE EXCEPTION 'image_set_prompt_revision_owner' USING ERRCODE='23514';
    END IF;
    IF NEW.source='manual' THEN RETURN NEW; END IF;
  END IF;
  SELECT * INTO operation FROM execution_operations WHERE id=NEW.operation_id;
  IF operation.image_set_id IS DISTINCT FROM NEW.image_set_id
    OR operation.image_set_context_id IS DISTINCT FROM NEW.context_id
    OR operation.image_set_item_id IS DISTINCT FROM NEW.item_id
    OR operation.input_hash IS DISTINCT FROM NEW.input_hash
    OR NOT EXISTS (SELECT 1 FROM execution_attempts a
                   WHERE a.id=NEW.attempt_id AND a.operation_id=NEW.operation_id) THEN
    RAISE EXCEPTION 'image_set_workflow_result_source' USING ERRCODE='23514';
  END IF;
  IF TG_TABLE_NAME='image_set_slot_prompt_versions' THEN
    IF operation.image_set_workflow_task IS DISTINCT FROM NEW.source
      OR operation.image_set_slot_draft_id IS DISTINCT FROM NEW.slot_draft_id
      OR operation.image_set_revision_draft_id IS DISTINCT FROM NEW.revision_draft_id
      OR operation.input_snapshot_json->>'reference_asset_id' IS DISTINCT FROM NEW.reference_asset_id THEN
      RAISE EXCEPTION 'image_set_workflow_prompt_source' USING ERRCODE='23514';
    END IF;
  ELSE
    SELECT * INTO source FROM composite_versions WHERE id=NEW.composite_id;
    IF operation.image_set_workflow_task IS DISTINCT FROM 'result_review'
      OR operation.image_set_review_composite_id IS DISTINCT FROM NEW.composite_id
      OR source.image_set_id IS DISTINCT FROM NEW.image_set_id
      OR source.image_set_item_id IS DISTINCT FROM NEW.item_id
      OR NEW.report_json->>'composite_id' IS DISTINCT FROM NEW.composite_id
      OR jsonb_typeof(NEW.report_json::jsonb->'items') IS DISTINCT FROM 'array' THEN
      RAISE EXCEPTION 'image_set_workflow_review_source' USING ERRCODE='23514';
    END IF;
    IF jsonb_array_length(NEW.report_json::jsonb->'items')=0 OR EXISTS (
      SELECT 1 FROM jsonb_array_elements(NEW.report_json::jsonb->'items') e
      WHERE NOT coalesce(e->>'status' IN ('passed','issue','unverifiable'),false)) THEN
      RAISE EXCEPTION 'image_set_workflow_review_status' USING ERRCODE='23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION image_set_workflow_operation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ctx image_set_workflow_contexts; draft image_set_slot_drafts; position image_set_generation_items;
BEGIN
  IF NEW.image_set_workflow_task IS NULL THEN
    IF NEW.input_snapshot_json->>'image_set_workflow_task' IS NOT NULL THEN
      RAISE EXCEPTION 'image_set_workflow_task_missing' USING ERRCODE='23514';
    END IF;
    IF NEW.source_kind='image_set' AND NEW.purpose='initial' THEN
      SELECT * INTO position FROM image_set_generation_items WHERE id=NEW.image_set_generation_item_id;
      IF position.context_id IS NOT NULL AND (
        position.confirmed_prompt_version_id IS NULL
        OR NEW.input_snapshot_json->>'confirmed_prompt_version_id' IS DISTINCT FROM position.confirmed_prompt_version_id
        OR NEW.input_snapshot_json->>'context_id' IS DISTINCT FROM position.context_id
        OR NEW.input_hash IS DISTINCT FROM position.input_hash
        OR NEW.input_snapshot_json::jsonb IS DISTINCT FROM position.snapshot_json::jsonb
        OR NOT EXISTS (SELECT 1 FROM image_set_slot_drafts d WHERE d.context_id=position.context_id
          AND d.item_id=position.item_id AND d.confirmed_prompt_version_id=position.confirmed_prompt_version_id)) THEN
        RAISE EXCEPTION 'image_set_workflow_initial_confirmation' USING ERRCODE='23514';
      END IF;
    END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO ctx FROM image_set_workflow_contexts WHERE id=NEW.image_set_context_id;
  IF NEW.input_snapshot_json->>'image_set_workflow_task' IS DISTINCT FROM NEW.image_set_workflow_task
    OR NEW.input_snapshot_json->>'context_id' IS DISTINCT FROM NEW.image_set_context_id
    OR NEW.input_snapshot_json->>'image_set_id' IS DISTINCT FROM NEW.image_set_id
    OR NEW.input_snapshot_json->>'item_id' IS DISTINCT FROM NEW.image_set_item_id
    OR NEW.input_snapshot_json->>'slot_draft_id' IS DISTINCT FROM NEW.image_set_slot_draft_id
    OR NEW.input_snapshot_json->>'revision_draft_id' IS DISTINCT FROM NEW.image_set_revision_draft_id
    OR NEW.input_snapshot_json->>'composite_id' IS DISTINCT FROM NEW.image_set_review_composite_id
    OR NEW.input_snapshot_json->>'language' IS DISTINCT FROM ctx.language
    OR NEW.input_snapshot_json->>'context_input_hash' IS DISTINCT FROM ctx.input_hash
    OR NOT EXISTS (SELECT 1 FROM jsonb_array_elements(ctx.snapshot_json::jsonb->'items') e
                   WHERE e->>'item_id'=NEW.image_set_item_id) THEN
    RAISE EXCEPTION 'image_set_workflow_task_snapshot' USING ERRCODE='23514';
  END IF;
  IF NEW.image_set_workflow_task='reference_analysis' THEN
    SELECT * INTO draft FROM image_set_slot_drafts WHERE id=NEW.image_set_slot_draft_id;
    IF draft.reference_asset_id IS NULL
      OR NEW.input_snapshot_json->>'reference_asset_id' IS DISTINCT FROM draft.reference_asset_id
      OR NEW.input_snapshot_json->>'draft_row_version' IS DISTINCT FROM draft.row_version::text
      OR NOT EXISTS (SELECT 1 FROM image_set_reference_assets a WHERE a.id=draft.reference_asset_id
        AND a.sha256=NEW.input_snapshot_json->>'reference_sha256') THEN
      RAISE EXCEPTION 'image_set_workflow_reference_source' USING ERRCODE='23514';
    END IF;
  ELSIF NEW.image_set_workflow_task='result_review' THEN
    IF NOT EXISTS (SELECT 1 FROM composite_versions c JOIN image_set_generations g ON g.id=c.image_set_generation_id
      WHERE c.id=NEW.image_set_review_composite_id AND c.image_set_id=NEW.image_set_id
        AND c.image_set_item_id=NEW.image_set_item_id AND g.context_id=NEW.image_set_context_id) THEN
      RAISE EXCEPTION 'image_set_workflow_review_owner' USING ERRCODE='23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION image_set_workflow_revision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.context_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM composite_versions c JOIN image_set_generations g ON g.id=c.image_set_generation_id
    WHERE c.id=NEW.source_composite_id AND c.image_set_id=NEW.image_set_id
      AND c.image_set_item_id=NEW.image_set_item_id AND g.context_id=NEW.context_id) THEN
    RAISE EXCEPTION 'image_set_workflow_revision_source' USING ERRCODE='23514';
  END IF;
  IF TG_OP='UPDATE' AND (
    (OLD.context_id IS NOT NULL AND (NEW.context_id IS DISTINCT FROM OLD.context_id
                                   OR NEW.image_set_item_id IS DISTINCT FROM OLD.image_set_item_id))
    OR ((NEW.context_id IS DISTINCT FROM OLD.context_id
         OR NEW.natural_language_feedback IS DISTINCT FROM OLD.natural_language_feedback
         OR NEW.selected_prompt_version_id IS DISTINCT FROM OLD.selected_prompt_version_id)
        AND (NEW.row_version<>OLD.row_version+1 OR NEW.preflight_input_sha256 IS NOT NULL
             OR NEW.preflight_result_json IS NOT NULL OR NEW.preflight_input_summary_json IS NOT NULL))) THEN
    RAISE EXCEPTION 'image_set_workflow_revision_stale' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION image_set_workflow_position_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE round image_set_generations;
BEGIN
  SELECT * INTO round FROM image_set_generations WHERE id=NEW.generation_id;
  IF NEW.context_id IS DISTINCT FROM round.context_id
    OR (NEW.context_id IS NOT NULL AND NEW.language IS DISTINCT FROM round.language) THEN
    RAISE EXCEPTION 'image_set_workflow_position_mode' USING ERRCODE='23514';
  END IF;
  IF NEW.context_id IS NULL THEN RETURN NEW; END IF;
  IF NOT EXISTS (SELECT 1 FROM image_set_workflow_contexts ctx,
      jsonb_array_elements(ctx.snapshot_json::jsonb->'items') e
    WHERE ctx.id=NEW.context_id AND e->>'item_id'=NEW.item_id) THEN
    RAISE EXCEPTION 'image_set_workflow_position_slot' USING ERRCODE='23514';
  END IF;
  IF NEW.confirmed_prompt_version_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM image_set_slot_prompt_versions p WHERE p.id=NEW.confirmed_prompt_version_id
      AND p.revision_draft_id IS NULL) THEN
    RAISE EXCEPTION 'image_set_workflow_position_prompt' USING ERRCODE='23514';
  END IF;
  IF TG_OP='UPDATE' THEN
    IF (to_jsonb(NEW)-ARRAY['snapshot_json','input_hash','row_version',
                            'latest_operation_id','confirmed_prompt_version_id'])
        IS DISTINCT FROM
       (to_jsonb(OLD)-ARRAY['snapshot_json','input_hash','row_version','latest_operation_id','confirmed_prompt_version_id'])
      OR (OLD.latest_operation_id IS NOT NULL AND (
        (to_jsonb(NEW)-'latest_operation_id') IS DISTINCT FROM (to_jsonb(OLD)-'latest_operation_id')
        OR NEW.latest_operation_id IS NULL)) THEN
      RAISE EXCEPTION 'image_set_workflow_position_immutable' USING ERRCODE='23514';
    END IF;
    IF (to_jsonb(NEW)-'latest_operation_id') IS DISTINCT FROM (to_jsonb(OLD)-'latest_operation_id')
      AND (NEW.row_version<>OLD.row_version+1 OR round.state<>'active' OR round.cancel_requested_at IS NOT NULL
           OR EXISTS (SELECT 1 FROM execution_operations o WHERE o.image_set_generation_item_id=OLD.id
                      AND o.id IS DISTINCT FROM NEW.latest_operation_id)) THEN
      RAISE EXCEPTION 'image_set_workflow_position_locked' USING ERRCODE='23514';
    END IF;
  END IF;
  IF NEW.latest_operation_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM execution_operations o WHERE o.id=NEW.latest_operation_id
      AND o.image_set_generation_item_id=NEW.id AND o.image_set_id=NEW.image_set_id
      AND o.image_set_item_id=NEW.item_id AND o.image_set_generation_id=NEW.generation_id) THEN
    RAISE EXCEPTION 'image_set_workflow_position_operation' USING ERRCODE='23514';
  END IF;
  IF NEW.latest_operation_id IS NOT NULL AND (TG_OP='INSERT' OR OLD.latest_operation_id IS NULL) THEN
    IF NOT EXISTS (SELECT 1 FROM execution_operations o
      JOIN image_set_slot_drafts d ON d.confirmed_prompt_version_id=NEW.confirmed_prompt_version_id
      WHERE o.id=NEW.latest_operation_id AND o.image_set_generation_item_id=NEW.id
        AND o.input_hash=NEW.input_hash AND o.input_snapshot_json::jsonb=NEW.snapshot_json::jsonb
        AND o.input_snapshot_json->>'confirmed_prompt_version_id'=NEW.confirmed_prompt_version_id
        AND d.context_id=NEW.context_id AND d.item_id=NEW.item_id) THEN
      RAISE EXCEPTION 'image_set_workflow_position_confirmation' USING ERRCODE='23514';
    END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION image_set_workflow_root_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM execution_operations o WHERE o.id IN
    (NEW.active_analysis_operation_id,NEW.active_planning_operation_id) AND o.image_set_workflow_task IS NOT NULL) THEN
    RAISE EXCEPTION 'image_set_workflow_root_pointer' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;
""")
    for table in (
        "image_set_workflow_contexts",
        "image_set_reference_assets",
        "image_set_slot_drafts",
        "image_set_slot_prompt_versions",
        "image_set_result_reviews",
    ):
        op.execute(
            f"CREATE TRIGGER is_workflow_record_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION image_set_workflow_record_guard()"
        )
    op.execute(
        "CREATE TRIGGER is_workflow_operation_guard BEFORE INSERT ON execution_operations "
        "FOR EACH ROW EXECUTE FUNCTION image_set_workflow_operation_guard()"
    )
    op.execute(
        "CREATE TRIGGER is_workflow_revision_guard BEFORE INSERT OR UPDATE ON image_set_image_revision_drafts "
        "FOR EACH ROW EXECUTE FUNCTION image_set_workflow_revision_guard()"
    )
    op.execute(
        "CREATE TRIGGER is_workflow_position_guard BEFORE INSERT OR UPDATE ON image_set_generation_items "
        "FOR EACH ROW EXECUTE FUNCTION image_set_workflow_position_guard()"
    )
    op.execute(
        "CREATE CONSTRAINT TRIGGER is_workflow_root_guard AFTER INSERT OR UPDATE ON image_sets "
        "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION image_set_workflow_root_guard()"
    )
    # Old planned-position guards remain byte-for-byte; new positions use the additional validator.
    current = op.get_bind().scalar(sa.text("SELECT pg_get_functiondef('image_set_generation_guard()'::regprocedure)"))
    before = "ELSIF TG_TABLE_NAME='image_set_generation_items' THEN"
    if current.count(before) != 1:
        raise RuntimeError("Unexpected generation guard; retain it for review")
    op.execute(
        current.replace(
            before,
            before
            + """
          IF NEW.context_id IS NOT NULL THEN
            RETURN NEW;
          END IF;""",
        )
    )


def downgrade() -> None:
    raise RuntimeError("Retain reference workflow versions; use a forward-compatible rollback")
