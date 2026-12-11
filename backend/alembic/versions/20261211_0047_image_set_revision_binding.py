"""Freeze revision bases and validate cancelled-round single-image continuation."""

from alembic import op

revision = "20261211_0047"
down_revision = "20261210_0046"
branch_labels = None
depends_on = None

REVISION_GUARD = """
CREATE OR REPLACE FUNCTION image_set_workflow_revision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.context_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM composite_versions c JOIN image_set_generations g ON g.id=c.image_set_generation_id
    WHERE c.id=NEW.source_composite_id AND c.image_set_id=NEW.image_set_id
      AND c.image_set_item_id=NEW.image_set_item_id AND g.context_id=NEW.context_id) THEN
    RAISE EXCEPTION 'image_set_workflow_revision_source' USING ERRCODE='23514';
  END IF;
  IF TG_OP='UPDATE' AND (
    (OLD.context_id IS NOT NULL AND (NEW.context_id IS DISTINCT FROM OLD.context_id
                                   OR NEW.image_set_item_id IS DISTINCT FROM OLD.image_set_item_id
                                   OR NEW.source_composite_id IS DISTINCT FROM OLD.source_composite_id))
    OR ((NEW.context_id IS DISTINCT FROM OLD.context_id
         OR (OLD.context_id IS NOT NULL AND (NEW.prompt IS DISTINCT FROM OLD.prompt
               OR NEW.copy_override IS DISTINCT FROM OLD.copy_override
               OR NEW.selected_asset_ids_json::jsonb IS DISTINCT FROM OLD.selected_asset_ids_json::jsonb))
         OR NEW.natural_language_feedback IS DISTINCT FROM OLD.natural_language_feedback
         OR NEW.selected_prompt_version_id IS DISTINCT FROM OLD.selected_prompt_version_id)
        AND (NEW.row_version<>OLD.row_version+1 OR NEW.preflight_input_sha256 IS NOT NULL
             OR NULLIF(NEW.preflight_result_json::jsonb,'null'::jsonb) IS NOT NULL
             OR NULLIF(NEW.preflight_input_summary_json::jsonb,'null'::jsonb) IS NOT NULL))) THEN
    RAISE EXCEPTION 'image_set_workflow_revision_stale' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;
"""

POSITION_GUARD = """
CREATE OR REPLACE FUNCTION image_set_workflow_position_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
    IF round.kind='single_revision' THEN
      IF NOT EXISTS (
        SELECT 1 FROM execution_operations o
        JOIN image_set_image_revision_drafts d ON d.accepted_operation_id=o.id
        JOIN composite_versions c ON c.id=d.source_composite_id
        JOIN image_set_generations source_round ON source_round.id=c.image_set_generation_id
        JOIN image_set_generation_items source_position ON source_position.id=c.image_set_generation_item_id
        WHERE o.id=NEW.latest_operation_id AND o.kind='image' AND o.purpose='revision'
          AND o.input_hash=NEW.input_hash AND o.input_snapshot_json::jsonb=NEW.snapshot_json::jsonb
          AND o.input_snapshot_json->>'revision_draft_id'=d.id
          AND (o.input_snapshot_json->>'revision_row_version')::integer=d.row_version-1
          AND o.input_snapshot_json->>'source_composite_id'=d.source_composite_id
          AND o.input_snapshot_json->>'confirmed_prompt_version_id'=NEW.confirmed_prompt_version_id
          AND round.source_composite_id=c.id AND source_round.cancel_requested_at IS NOT NULL
          AND d.image_set_id=NEW.image_set_id AND d.context_id=NEW.context_id AND d.image_set_item_id=NEW.item_id
          AND source_position.confirmed_prompt_version_id=NEW.confirmed_prompt_version_id
      ) THEN
        RAISE EXCEPTION 'image_set_workflow_revision_confirmation' USING ERRCODE='23514';
      END IF;
    ELSIF NOT EXISTS (SELECT 1 FROM execution_operations o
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
"""

def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(REVISION_GUARD)
    op.execute(POSITION_GUARD)

def downgrade() -> None:
    raise RuntimeError("Retain accepted revision provenance; use a forward-compatible rollback")
