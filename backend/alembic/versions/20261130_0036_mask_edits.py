"""Immutable mask inputs and constrained cross-base composite lineage.

Revision ID: 20261130_0036
Revises: 20261124_0035
"""
from alembic import op

revision = "20261130_0036"
down_revision = "20261124_0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE mask_assets (
      id VARCHAR(36) PRIMARY KEY, created_at TIMESTAMP WITH TIME ZONE NOT NULL,
      task_id VARCHAR(36) NOT NULL REFERENCES production_tasks(id) ON DELETE RESTRICT,
      item_id VARCHAR(36) NOT NULL REFERENCES production_items(id) ON DELETE RESTRICT,
      base_artifact_id VARCHAR(36) NOT NULL REFERENCES execution_artifacts(id) ON DELETE RESTRICT,
      parent_composite_id VARCHAR(36) NOT NULL REFERENCES composite_versions(id) ON DELETE RESTRICT,
      input_sha256 VARCHAR(64) NOT NULL, snapshot_json JSON NOT NULL
    )
    """)
    op.create_index("ix_mask_assets_task_id", "mask_assets", ["task_id"])
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
    CREATE FUNCTION m103_mask_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'mask_asset_immutable' USING ERRCODE='23514';
      END IF;
      IF NOT EXISTS (SELECT 1 FROM composite_versions c JOIN execution_artifacts a ON a.id=c.base_artifact_id
        WHERE c.id=NEW.parent_composite_id AND c.task_id=NEW.task_id AND c.item_id=NEW.item_id
          AND c.base_artifact_id=NEW.base_artifact_id AND a.asset_kind='base_image') THEN
        RAISE EXCEPTION 'mask_source_owner' USING ERRCODE='23514';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER m103_guard BEFORE INSERT OR UPDATE OR DELETE ON mask_assets
      FOR EACH ROW EXECUTE FUNCTION m103_mask_guard();
    """)
    op.execute("""
    CREATE OR REPLACE FUNCTION m102_composition_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE base_op execution_operations; base_record execution_artifacts; output_record execution_artifacts;
    BEGIN
      IF TG_TABLE_NAME IN ('font_versions','composition_template_versions','text_layer_versions',
                          'layout_versions','composite_versions') AND TG_OP IN ('UPDATE','DELETE') THEN
        RAISE EXCEPTION 'composition_version_immutable' USING ERRCODE='23514';
      END IF;
      IF TG_TABLE_NAME IN ('font_versions','composition_template_versions') THEN RETURN NEW; END IF;
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'composition_record_protected' USING ERRCODE='23514'; END IF;
      IF NOT EXISTS (SELECT 1 FROM production_items i JOIN production_batches b ON b.id=i.batch_id
                     WHERE i.id=NEW.item_id AND b.task_id=NEW.task_id) THEN
        RAISE EXCEPTION 'composition_item_owner' USING ERRCODE='23514';
      END IF;
      IF TG_TABLE_NAME='text_layer_versions' THEN
        IF NOT EXISTS (SELECT 1 FROM slot_plans s JOIN plan_snapshots p ON p.id=s.plan_id
          WHERE s.id=NEW.slot_plan_id AND s.item_id=NEW.item_id AND p.task_id=NEW.task_id
            AND p.status='accepted' AND s.content_language=NEW.content_language) THEN
          RAISE EXCEPTION 'composition_text_plan_owner' USING ERRCODE='23514';
        END IF;
        IF NEW.parent_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM text_layer_versions t
          WHERE t.id=NEW.parent_id AND t.task_id=NEW.task_id AND t.item_id=NEW.item_id) THEN
          RAISE EXCEPTION 'composition_text_parent_owner' USING ERRCODE='23514';
        END IF;
      ELSIF TG_TABLE_NAME='layout_versions' THEN
        IF NEW.parent_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM layout_versions l
          WHERE l.id=NEW.parent_id AND l.task_id=NEW.task_id AND l.item_id=NEW.item_id) THEN
          RAISE EXCEPTION 'composition_layout_parent_owner' USING ERRCODE='23514';
        END IF;
      ELSE
        SELECT * INTO base_record FROM execution_artifacts WHERE id=NEW.base_artifact_id;
        SELECT o.* INTO base_op FROM execution_operations o JOIN execution_attempts a ON a.operation_id=o.id
          WHERE a.id=base_record.attempt_id;
        IF base_record.asset_kind IS DISTINCT FROM 'base_image' OR base_op.item_id IS DISTINCT FROM NEW.item_id
           OR base_op.prototype_task_id IS DISTINCT FROM NEW.task_id THEN
          RAISE EXCEPTION 'composition_base_owner' USING ERRCODE='23514';
        END IF;
        IF NEW.parent_composite_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM composite_versions c
          WHERE c.id=NEW.parent_composite_id AND c.task_id=NEW.task_id AND c.item_id=NEW.item_id
            AND (c.base_artifact_id=NEW.base_artifact_id OR
              (TG_TABLE_NAME='composite_versions' AND EXISTS (SELECT 1 FROM mask_assets m
                WHERE m.id=base_op.input_snapshot_json->>'mask_asset_id'
                  AND m.task_id=NEW.task_id AND m.item_id=NEW.item_id
                  AND m.base_artifact_id=c.base_artifact_id AND m.parent_composite_id=c.id)))) THEN
          RAISE EXCEPTION 'composition_parent_owner' USING ERRCODE='23514';
        END IF;
        IF TG_TABLE_NAME='composition_drafts' THEN
          IF NEW.content_language IS DISTINCT FROM base_op.input_snapshot_json->>'content_language' THEN
            RAISE EXCEPTION 'composition_language_conflict' USING ERRCODE='23514';
          END IF;
          IF TG_OP='UPDATE' AND (OLD.accepted_operation_id IS NOT NULL OR NEW.task_id<>OLD.task_id
            OR NEW.item_id<>OLD.item_id OR NEW.base_artifact_id<>OLD.base_artifact_id
            OR NEW.parent_composite_id IS DISTINCT FROM OLD.parent_composite_id
            OR NEW.template_version_id<>OLD.template_version_id OR NEW.content_language<>OLD.content_language) THEN
            RAISE EXCEPTION 'composition_draft_identity_immutable' USING ERRCODE='23514';
          END IF;
          IF NEW.accepted_operation_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM execution_operations o
            WHERE o.id=NEW.accepted_operation_id AND o.item_id=NEW.item_id
              AND o.prototype_task_id=NEW.task_id AND o.kind='local_composition') THEN
            RAISE EXCEPTION 'composition_draft_operation_owner' USING ERRCODE='23514';
          END IF;
        ELSE
          SELECT * INTO output_record FROM execution_artifacts WHERE id=NEW.artifact_id;
          IF output_record.asset_kind IS DISTINCT FROM 'composite_image'
            OR output_record.sha256 IS DISTINCT FROM NEW.output_sha256
            OR output_record.attempt_id IS DISTINCT FROM NEW.execution_attempt_id
            OR base_record.attempt_id IS DISTINCT FROM NEW.origin_base_attempt_id
            OR NOT EXISTS (SELECT 1 FROM execution_attempts a JOIN execution_operations o ON o.id=a.operation_id
              WHERE a.id=NEW.execution_attempt_id AND o.item_id=NEW.item_id AND o.prototype_task_id=NEW.task_id
                AND o.plan_id=NEW.source_plan_id)
            OR NOT EXISTS (SELECT 1 FROM text_layer_versions t WHERE t.id=NEW.text_layer_version_id
              AND t.item_id=NEW.item_id AND t.task_id=NEW.task_id)
            OR NOT EXISTS (SELECT 1 FROM layout_versions l WHERE l.id=NEW.layout_version_id
              AND l.item_id=NEW.item_id AND l.task_id=NEW.task_id) THEN
            RAISE EXCEPTION 'composition_output_owner' USING ERRCODE='23514';
          END IF;
          IF NEW.is_original_composite AND NOT EXISTS (SELECT 1 FROM production_items i
            JOIN execution_attempts a ON a.id=i.first_attempt_id JOIN execution_operations o ON o.id=a.operation_id
            WHERE i.id=NEW.item_id AND i.first_attempt_id=NEW.execution_attempt_id AND o.purpose='initial'
              AND o.input_snapshot_json->'composition' IS NOT NULL) THEN
            RAISE EXCEPTION 'composition_original_provenance' USING ERRCODE='23514';
          END IF;
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)


def downgrade() -> None:
    raise RuntimeError("Retain mask/composition/ledger evidence; no compatible downgrade build")
