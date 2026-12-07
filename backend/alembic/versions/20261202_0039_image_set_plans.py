"""Immutable language-specific image-set plans and mutually exclusive text work."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261202_0039"
down_revision = "20261202_0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("image_sets") as batch:
        batch.add_column(sa.Column("active_planning_operation_id", sa.String(36)))
        batch.create_foreign_key(
            "fk_image_set_active_planning", "execution_operations", ["active_planning_operation_id"], ["id"],
        )
        batch.create_check_constraint(
            "ck_image_set_one_text_task",
            "active_analysis_operation_id IS NULL OR active_planning_operation_id IS NULL",
        )
    op.create_table(
        "image_set_plan_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("image_set_id", sa.String(36), sa.ForeignKey("image_sets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("parent_version_id", sa.String(36)),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column(
            "operation_id", sa.String(36), sa.ForeignKey("execution_operations.id", ondelete="RESTRICT"), unique=True,
        ),
        sa.Column(
            "artifact_id", sa.String(36), sa.ForeignKey("execution_artifacts.id", ondelete="RESTRICT"), unique=True,
        ),
        sa.Column("input_revision", sa.Integer(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("document_json", sa.JSON(), nullable=False),
        sa.Column("suggestions_json", sa.JSON()),
        sa.UniqueConstraint("id", "image_set_id", "language", name="uq_image_set_plan_owner_language"),
        sa.ForeignKeyConstraint(
            ["parent_version_id", "image_set_id", "language"],
            ["image_set_plan_versions.id", "image_set_plan_versions.image_set_id", "image_set_plan_versions.language"],
            name="fk_image_set_plan_parent", ondelete="RESTRICT",
        ),
        sa.CheckConstraint("language IN ('zh','ms','id','fil')", name="ck_image_set_plan_language"),
        sa.CheckConstraint("input_revision > 0 AND schema_version > 0", name="ck_image_set_plan_versions"),
        sa.CheckConstraint(
            "(source='manual' AND operation_id IS NULL AND artifact_id IS NULL) OR "
            "(source='ai' AND operation_id IS NOT NULL AND artifact_id IS NOT NULL)", name="ck_image_set_plan_source",
        ),
    )
    op.create_index("ix_image_set_plan_versions_image_set_id", "image_set_plan_versions", ["image_set_id"])
    op.create_table(
        "image_set_plan_heads",
        sa.Column("image_set_id", sa.String(36), sa.ForeignKey("image_sets.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("language", sa.String(8), primary_key=True),
        sa.Column("version_id", sa.String(36), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id", "image_set_id", "language"],
            ["image_set_plan_versions.id", "image_set_plan_versions.image_set_id", "image_set_plan_versions.language"],
            name="fk_image_set_plan_head", ondelete="RESTRICT",
        ),
    )
    if op.get_bind().dialect.name == "postgresql":
        _postgres_guards()


def _postgres_guards() -> None:
    op.execute("""
    CREATE FUNCTION image_set_plan_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP<>'INSERT' THEN
        RAISE EXCEPTION 'image_set_plan_immutable' USING ERRCODE='23514';
      END IF;
      IF (NEW.document_json->>'language') IS DISTINCT FROM NEW.language THEN
        RAISE EXCEPTION 'image_set_plan_document_language' USING ERRCODE='23514';
      END IF;
      IF NEW.source='ai' AND NOT EXISTS (
        SELECT 1 FROM execution_operations o
          JOIN execution_attempts a ON a.operation_id=o.id
          JOIN execution_artifacts f ON f.attempt_id=a.id
          WHERE o.id=NEW.operation_id AND o.image_set_id=NEW.image_set_id AND o.kind='text'
            AND o.input_snapshot_json->>'text_task'='planning'
            AND o.input_snapshot_json->>'language'=NEW.language
            AND o.input_snapshot_json->>'planning_input_hash'=NEW.input_hash
            AND (o.input_snapshot_json->>'parent_plan_id') IS NOT DISTINCT FROM NEW.parent_version_id
            AND o.source_draft_revision=NEW.input_revision
            AND f.id=NEW.artifact_id AND f.asset_kind='provider_text'
      ) THEN
        RAISE EXCEPTION 'image_set_plan_execution_mismatch' USING ERRCODE='23514';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER image_set_plan_guard BEFORE INSERT OR UPDATE OR DELETE ON image_set_plan_versions
      FOR EACH ROW EXECUTE FUNCTION image_set_plan_guard();

    CREATE FUNCTION image_set_analysis_kind_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM execution_operations o WHERE o.id=NEW.operation_id
        AND COALESCE(o.input_snapshot_json->>'text_task','analysis')='analysis') THEN
        RAISE EXCEPTION 'image_set_analysis_task_mismatch' USING ERRCODE='23514';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER image_set_analysis_kind_guard BEFORE INSERT ON image_set_analyses
      FOR EACH ROW EXECUTE FUNCTION image_set_analysis_kind_guard();

    CREATE OR REPLACE FUNCTION image_set_pointer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.active_analysis_operation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM execution_operations o WHERE o.id=NEW.active_analysis_operation_id
          AND o.image_set_id=NEW.id AND o.kind='text'
          AND COALESCE(o.input_snapshot_json->>'text_task','analysis')='analysis') THEN
        RAISE EXCEPTION 'image_set_operation_owner_mismatch' USING ERRCODE='23514';
      END IF;
      IF NEW.active_planning_operation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM execution_operations o WHERE o.id=NEW.active_planning_operation_id
          AND o.image_set_id=NEW.id AND o.kind='text' AND o.input_snapshot_json->>'text_task'='planning') THEN
        RAISE EXCEPTION 'image_set_planning_owner_mismatch' USING ERRCODE='23514';
      END IF;
      IF NEW.latest_analysis_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM image_set_analyses a WHERE a.id=NEW.latest_analysis_id AND a.image_set_id=NEW.id) THEN
        RAISE EXCEPTION 'image_set_analysis_pointer_mismatch' USING ERRCODE='23514';
      END IF;
      RETURN NULL;
    END $$;
    """)


def downgrade() -> None:
    raise RuntimeError("Retain image-set plan versions and execution history; use a compatible application rollback")
