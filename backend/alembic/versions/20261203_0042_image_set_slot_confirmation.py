"""Preserve pending positions and freeze each input when individually accepted."""

import sqlalchemy as sa

from alembic import op

revision = "20261203_0042"
down_revision = "20261202_0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("image_set_generations") as batch:
        batch.add_column(sa.Column("confirmation_mode", sa.String(16), nullable=False, server_default="all"))
        batch.create_check_constraint("ck_image_set_confirmation_mode", "confirmation_mode IN ('all','per_slot')")
    with op.batch_alter_table("image_set_generation_items") as batch:
        batch.add_column(sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"))
        batch.create_check_constraint("ck_image_set_position_version", "row_version > 0")
    if op.get_bind().dialect.name != "postgresql":
        return
    current = op.get_bind().execute(sa.text(
        "SELECT pg_get_functiondef('image_set_generation_guard()'::regprocedure)"
    )).scalar_one()
    before = """IF to_jsonb(NEW) - 'latest_operation_id' IS DISTINCT FROM to_jsonb(OLD) - 'latest_operation_id' THEN
            RAISE EXCEPTION 'image_set_generation_item_immutable' USING ERRCODE='23514';
          END IF;"""
    after = """IF to_jsonb(NEW) - ARRAY['latest_operation_id','row_version','snapshot_json','input_hash']
              IS DISTINCT FROM to_jsonb(OLD) - ARRAY['latest_operation_id','row_version','snapshot_json','input_hash']
            OR (OLD.latest_operation_id IS NOT NULL AND NEW.latest_operation_id IS NULL) THEN
            RAISE EXCEPTION 'image_set_generation_item_immutable' USING ERRCODE='23514';
          END IF;
          IF NEW.snapshot_json::jsonb IS DISTINCT FROM OLD.snapshot_json::jsonb
              OR NEW.input_hash IS DISTINCT FROM OLD.input_hash OR NEW.row_version <> OLD.row_version THEN
            IF OLD.latest_operation_id IS NOT NULL OR NEW.latest_operation_id IS NOT NULL
              OR EXISTS (SELECT 1 FROM execution_operations o WHERE o.image_set_generation_item_id=OLD.id)
              OR NOT EXISTS (SELECT 1 FROM image_set_generations g WHERE g.id=OLD.generation_id
                  AND g.confirmation_mode='per_slot' AND g.cancel_requested_at IS NULL AND g.state='active')
              OR NEW.row_version <> OLD.row_version + 1
              OR (NEW.snapshot_json::jsonb - ARRAY['composition','user_prompt','base_prompt'])
                  IS DISTINCT FROM (OLD.snapshot_json::jsonb - ARRAY['composition','user_prompt','base_prompt'])
              OR ((NEW.snapshot_json::jsonb->'composition') - 'copy')
                  IS DISTINCT FROM ((OLD.snapshot_json::jsonb->'composition') - 'copy') THEN
              RAISE EXCEPTION 'image_set_generation_item_immutable' USING ERRCODE='23514';
            END IF;
          END IF;
          IF OLD.latest_operation_id IS NULL AND NEW.latest_operation_id IS NOT NULL
            AND EXISTS (SELECT 1 FROM image_set_generations g WHERE g.id=NEW.generation_id
              AND g.confirmation_mode='per_slot')
            AND NOT EXISTS (SELECT 1 FROM execution_operations o WHERE o.id=NEW.latest_operation_id
              AND o.input_hash=NEW.input_hash AND o.input_snapshot_json::jsonb=NEW.snapshot_json::jsonb) THEN
            RAISE EXCEPTION 'image_set_generation_input_mismatch' USING ERRCODE='23514';
          END IF;"""
    if current.count(before) != 1:
        raise RuntimeError("Unexpected image-set generation guard; preserve it for review")
    op.execute(current.replace(before, after))


def downgrade() -> None:
    raise RuntimeError("Retain individually accepted image-set inputs; use a forward-compatible rollback")
