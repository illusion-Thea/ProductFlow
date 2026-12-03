"""Complete model-rendered image-set results retain truthful layer provenance."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261203_0043"
down_revision = "20261203_0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("composite_versions") as batch:
        batch.add_column(sa.Column("render_mode", sa.String(24), nullable=False, server_default="local_overlay"))
        for column in ("base_artifact_id", "text_layer_version_id", "layout_version_id"):
            batch.alter_column(column, existing_type=sa.String(36), nullable=True)
        batch.create_check_constraint("ck_composite_render_mode", """
            (render_mode='native' AND image_set_id IS NOT NULL AND base_artifact_id IS NULL
             AND text_layer_version_id IS NULL AND layout_version_id IS NULL) OR
            (render_mode='local_overlay' AND base_artifact_id IS NOT NULL
             AND text_layer_version_id IS NOT NULL AND layout_version_id IS NOT NULL)
        """)
    op.add_column("image_set_image_revision_drafts", sa.Column("copy_override", sa.Text(), nullable=True))
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
    CREATE FUNCTION image_set_native_result_guard(candidate composite_versions)
    RETURNS void LANGUAGE plpgsql AS $$
    DECLARE artifact execution_artifacts; accepted execution_operations; parent composite_versions;
            target image_set_generations;
    BEGIN
      SELECT * INTO artifact FROM execution_artifacts WHERE id=candidate.artifact_id;
      SELECT o.* INTO accepted FROM execution_operations o JOIN execution_attempts a ON a.operation_id=o.id
        WHERE a.id=candidate.execution_attempt_id;
      IF artifact.asset_kind IS DISTINCT FROM 'native_image'
        OR artifact.sha256 IS DISTINCT FROM candidate.output_sha256
        OR artifact.attempt_id IS DISTINCT FROM candidate.execution_attempt_id
        OR candidate.origin_base_attempt_id IS DISTINCT FROM candidate.execution_attempt_id
        OR accepted.image_set_generation_item_id IS DISTINCT FROM candidate.image_set_generation_item_id
        OR accepted.image_set_id IS DISTINCT FROM candidate.image_set_id
        OR accepted.image_set_item_id IS DISTINCT FROM candidate.image_set_item_id
        OR accepted.image_set_generation_id IS DISTINCT FROM candidate.image_set_generation_id
        OR accepted.kind IS DISTINCT FROM 'image'
        OR accepted.input_snapshot_json->>'render_mode' IS DISTINCT FROM 'native'
        OR candidate.input_sha256 IS DISTINCT FROM accepted.input_hash
        OR candidate.is_original_composite IS DISTINCT FROM (accepted.purpose='initial') THEN
        RAISE EXCEPTION 'image_set_native_output_owner' USING ERRCODE='23514';
      END IF;
      IF candidate.parent_composite_id IS DISTINCT FROM (accepted.input_snapshot_json->>'source_composite_id') THEN
        RAISE EXCEPTION 'image_set_native_parent_snapshot' USING ERRCODE='23514';
      END IF;
      IF candidate.parent_composite_id IS NOT NULL THEN
        SELECT * INTO parent FROM composite_versions WHERE id=candidate.parent_composite_id;
        SELECT * INTO target FROM image_set_generations WHERE id=candidate.image_set_generation_id;
        IF parent.render_mode IS DISTINCT FROM 'native'
          OR parent.image_set_id IS DISTINCT FROM candidate.image_set_id
          OR parent.image_set_item_id IS DISTINCT FROM candidate.image_set_item_id
          OR accepted.input_snapshot_json->'source_base'->>'id' IS DISTINCT FROM parent.artifact_id
          OR NOT (parent.image_set_generation_item_id=candidate.image_set_generation_item_id
                  OR (target.kind='single_revision' AND target.source_composite_id=parent.id)) THEN
          RAISE EXCEPTION 'image_set_native_parent_owner' USING ERRCODE='23514';
        END IF;
      END IF;
    END $$;
    """)
    # Preserve every historical overlay/prototype guard and the immutable-update check.
    definition = op.get_bind().scalar(sa.text(
        "SELECT pg_get_functiondef('image_set_composition_guard()'::regprocedure)"
    ))
    anchor = "IF NEW.image_set_id IS NULL THEN RETURN NEW; END IF;"
    if definition.count(anchor) != 1:
        raise RuntimeError("Unexpected image-set composition guard; preserve it for review")
    op.execute(definition.replace(anchor, anchor + """
      IF TG_TABLE_NAME='composite_versions' THEN
        IF NEW.render_mode='native' THEN
          PERFORM image_set_native_result_guard(NEW);
          RETURN NEW;
        END IF;
      END IF;
    """))
    # Native pending positions store their editable copy at the top level. Keep all other
    # evidence immutable and retain the existing accepted-position / row-version checks.
    generation_guard = op.get_bind().scalar(sa.text(
        "SELECT pg_get_functiondef('image_set_generation_guard()'::regprocedure)"
    ))
    editable_fields = "ARRAY['composition','user_prompt','base_prompt']"
    if generation_guard.count(editable_fields) != 2:
        raise RuntimeError("Unexpected pending image-set guard; preserve it for review")
    op.execute(generation_guard.replace(editable_fields, """(CASE
        WHEN OLD.snapshot_json->>'render_mode'='native' THEN ARRAY['copy','user_prompt','base_prompt']
        ELSE ARRAY['composition','user_prompt','base_prompt'] END)"""))


def downgrade() -> None:
    raise RuntimeError("Retain complete-image results and accepted requests; use a compatible rollback")
