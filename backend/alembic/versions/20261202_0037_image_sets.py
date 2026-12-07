"""Independent saved image sets and immutable seven-section analysis history."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261202_0037"
down_revision = "20261130_0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "image_sets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.String(160)),
        sa.Column("product_id", sa.String(36), sa.ForeignKey("products.id", ondelete="RESTRICT")),
        sa.Column("draft_json", sa.JSON(), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("active_analysis_operation_id", sa.String(36)),
        sa.Column("latest_analysis_id", sa.String(36)),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("row_version > 0 AND draft_revision > 0", name="ck_image_set_versions"),
    )
    op.create_index("ix_image_sets_updated_at", "image_sets", ["updated_at"])
    op.create_table(
        "image_set_assets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("image_set_id", sa.String(36), sa.ForeignKey("image_sets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("original_path", sa.Text(), nullable=False, unique=True),
        sa.Column("original_sha256", sa.String(64), nullable=False),
        sa.Column("normalized_path", sa.Text(), nullable=False, unique=True),
        sa.Column("normalized_sha256", sa.String(64), nullable=False),
        sa.Column("mime_type", sa.String(80), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("position >= 0 AND position < 6", name="ck_image_set_asset_position"),
        sa.CheckConstraint("width > 0 AND height > 0 AND byte_size > 0", name="ck_image_set_asset_size"),
    )
    op.create_index("ix_image_set_assets_image_set_id", "image_set_assets", ["image_set_id"])
    op.create_index(
        "uq_image_set_active_position",
        "image_set_assets",
        ["image_set_id", "position"],
        unique=True,
        postgresql_where=sa.text("active"),
        sqlite_where=sa.text("active = 1"),
    )
    with op.batch_alter_table("execution_operations") as batch:
        batch.add_column(sa.Column("image_set_id", sa.String(36)))
        batch.create_foreign_key("fk_operation_image_set", "image_sets", ["image_set_id"], ["id"], ondelete="RESTRICT")
        batch.drop_constraint("ck_operation_exact_owner", type_="check")
        batch.create_check_constraint(
            "ck_operation_exact_owner",
            "(source_kind='prototype' AND prototype_task_id IS NOT NULL AND image_session_task_id IS NULL "
            "AND workflow_node_run_id IS NULL AND image_set_id IS NULL) OR "
            "(source_kind='image_session' AND prototype_task_id IS NULL "
            "AND image_session_task_id IS NOT NULL AND workflow_node_run_id IS NULL AND image_set_id IS NULL) OR "
            "(source_kind='workflow' AND prototype_task_id IS NULL AND image_session_task_id IS NULL "
            "AND workflow_node_run_id IS NOT NULL AND image_set_id IS NULL) OR "
            "(source_kind='image_set' AND image_set_id IS NOT NULL AND prototype_task_id IS NULL "
            "AND image_session_task_id IS NULL AND workflow_node_run_id IS NULL "
            "AND item_id IS NULL AND plan_id IS NULL AND experiment_run_id IS NULL)",
        )
    op.create_index("ix_execution_operations_image_set_id", "execution_operations", ["image_set_id"])
    op.create_index(
        "uq_image_set_active_analysis",
        "execution_operations",
        ["image_set_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'text' AND state IN ('queued','running')"),
        sqlite_where=sa.text("kind = 'text' AND state IN ('queued','running')"),
    )
    op.create_table(
        "image_set_analyses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("image_set_id", sa.String(36), sa.ForeignKey("image_sets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column(
            "operation_id",
            sa.String(36),
            sa.ForeignKey("execution_operations.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "artifact_id",
            sa.String(36),
            sa.ForeignKey("execution_artifacts.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("input_revision", sa.Integer(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
    )
    op.create_index("ix_image_set_analyses_image_set_id", "image_set_analyses", ["image_set_id"])
    with op.batch_alter_table("image_sets") as batch:
        batch.create_foreign_key(
            "fk_image_set_active_operation", "execution_operations", ["active_analysis_operation_id"], ["id"]
        )
        batch.create_foreign_key("fk_image_set_latest_analysis", "image_set_analyses", ["latest_analysis_id"], ["id"])
    if op.get_bind().dialect.name == "postgresql":
        _postgres_guards()


def _postgres_guards() -> None:
    op.execute("""
    CREATE FUNCTION image_set_record_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_TABLE_NAME='image_set_analyses' THEN
        IF TG_OP<>'INSERT' THEN
          RAISE EXCEPTION 'image_set_analysis_immutable' USING ERRCODE='23514';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM execution_operations o
            JOIN execution_attempts a ON a.operation_id=o.id
            JOIN execution_artifacts f ON f.attempt_id=a.id
            WHERE o.id=NEW.operation_id AND o.image_set_id=NEW.image_set_id AND o.kind='text'
              AND f.id=NEW.artifact_id AND f.asset_kind='provider_text'
              AND o.source_draft_revision=NEW.input_revision AND o.input_hash=NEW.input_hash) THEN
          RAISE EXCEPTION 'image_set_analysis_owner_mismatch' USING ERRCODE='23514';
        END IF;
      ELSIF TG_TABLE_NAME='image_set_assets' THEN
        IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND
          (to_jsonb(NEW)-ARRAY['active','position']) <> (to_jsonb(OLD)-ARRAY['active','position'])) THEN
          RAISE EXCEPTION 'image_set_evidence_immutable' USING ERRCODE='23514';
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER image_set_analysis_guard BEFORE INSERT OR UPDATE OR DELETE ON image_set_analyses
      FOR EACH ROW EXECUTE FUNCTION image_set_record_guard();
    CREATE TRIGGER image_set_asset_guard BEFORE UPDATE OR DELETE ON image_set_assets
      FOR EACH ROW EXECUTE FUNCTION image_set_record_guard();
    CREATE FUNCTION image_set_pointer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.active_analysis_operation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM execution_operations o WHERE o.id=NEW.active_analysis_operation_id
          AND o.image_set_id=NEW.id AND o.kind='text') THEN
        RAISE EXCEPTION 'image_set_operation_owner_mismatch' USING ERRCODE='23514';
      END IF;
      IF NEW.latest_analysis_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM image_set_analyses a WHERE a.id=NEW.latest_analysis_id AND a.image_set_id=NEW.id) THEN
        RAISE EXCEPTION 'image_set_analysis_pointer_mismatch' USING ERRCODE='23514';
      END IF;
      RETURN NULL;
    END $$;
    CREATE CONSTRAINT TRIGGER image_set_pointer_guard AFTER INSERT OR UPDATE ON image_sets
      DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION image_set_pointer_guard();
    """)


def downgrade() -> None:
    raise RuntimeError("Retain saved image-set evidence and execution history; use a compatible application rollback")
