"""Accepted image-set rounds and explicit layered-composition ownership."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261202_0040"
down_revision = "20261202_0039"
branch_labels = None
depends_on = None

OWNER_COLUMNS = ("image_set_id", "image_set_item_id", "image_set_generation_id", "image_set_generation_item_id")
POSITION_COLUMNS = ("image_set_generation_item_id", "image_set_id", "image_set_item_id", "image_set_generation_id")
POSITION_TARGETS = ("id", "image_set_id", "item_id", "generation_id")


def _record() -> list[sa.Column]:
    return [sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)]


def _root() -> sa.Column:
    return sa.Column("image_set_id", sa.String(36), sa.ForeignKey("image_sets.id", ondelete="RESTRICT"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "image_set_items", *_record(), _root(),
        sa.Column("kind", sa.String(16), nullable=False), sa.Column("number", sa.Integer(), nullable=False),
        sa.UniqueConstraint("image_set_id", "kind", "number", name="uq_image_set_item_position"),
        sa.UniqueConstraint("id", "image_set_id", name="uq_image_set_item_owner"),
        sa.CheckConstraint("kind IN ('selling','scene','white','detail') AND number BETWEEN 1 AND 10",
                           name="ck_image_set_item_position"),
    )
    op.create_table(
        "image_set_generations", *_record(), _root(),
        sa.Column("plan_version_id", sa.String(36), nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("accepted_by_label", sa.String(160), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("status_version", sa.Integer(), nullable=False),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("id", "image_set_id", name="uq_image_set_generation_owner"),
        sa.ForeignKeyConstraint(
            ["plan_version_id", "image_set_id", "language"],
            ["image_set_plan_versions.id", "image_set_plan_versions.image_set_id", "image_set_plan_versions.language"],
            name="fk_image_set_generation_plan", ondelete="RESTRICT",
        ),
        sa.CheckConstraint("state IN ('active','finished','cancelled')", name="ck_image_set_generation_state"),
        sa.CheckConstraint("row_version > 0 AND status_version > 0", name="ck_image_set_generation_versions"),
    )
    op.create_index("uq_image_set_active_generation", "image_set_generations", ["image_set_id"], unique=True,
                    postgresql_where=sa.text("state = 'active'"), sqlite_where=sa.text("state = 'active'"))
    op.create_table(
        "image_set_generation_items", *_record(), _root(),
        sa.Column("generation_id", sa.String(36), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("latest_operation_id", sa.String(36),
                  sa.ForeignKey("execution_operations.id", name="fk_image_set_item_operation", use_alter=True)),
        sa.UniqueConstraint("generation_id", "item_id", name="uq_image_set_generation_position"),
        sa.UniqueConstraint("id", "image_set_id", "item_id", "generation_id",
                            name="uq_image_set_generation_item_owner"),
        sa.ForeignKeyConstraint(["generation_id", "image_set_id"],
                                ["image_set_generations.id", "image_set_generations.image_set_id"],
                                name="fk_image_set_generation_item_round", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["item_id", "image_set_id"], ["image_set_items.id", "image_set_items.image_set_id"],
                                name="fk_image_set_generation_item_position", ondelete="RESTRICT"),
    )
    for table in ("image_set_items", "image_set_generations", "image_set_generation_items"):
        op.create_index(f"ix_{table}_image_set_id", table, ["image_set_id"])
    op.create_index("ix_image_set_generation_items_generation_id", "image_set_generation_items", ["generation_id"])
    _operations()
    _composition()
    op.create_table(
        "composite_download_events", *_record(),
        sa.Column("composite_id", sa.String(36), sa.ForeignKey("composite_versions.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("actor_label", sa.String(160), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False), sa.Column("byte_size", sa.Integer(), nullable=False),
    )
    op.create_index("ix_composite_download_events_composite_id", "composite_download_events", ["composite_id"])
    op.create_table(
        "composite_download_states",
        sa.Column("composite_id", sa.String(36), sa.ForeignKey("composite_versions.id", ondelete="RESTRICT"),
                  primary_key=True),
        sa.Column("first_event_id", sa.String(36), sa.ForeignKey("composite_download_events.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("first_completed_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        _guards()


def _operations() -> None:
    with op.batch_alter_table("execution_operations") as batch:
        for column in OWNER_COLUMNS[1:]:
            batch.add_column(sa.Column(column, sa.String(36)))
        batch.create_foreign_key("fk_operation_image_set_position", "image_set_generation_items",
                                 POSITION_COLUMNS, POSITION_TARGETS, ondelete="RESTRICT")
        batch.create_check_constraint(
            "ck_image_set_operation_position",
            "(source_kind != 'image_set' AND image_set_item_id IS NULL AND image_set_generation_id IS NULL "
            "AND image_set_generation_item_id IS NULL) OR "
            "(source_kind = 'image_set' AND ((kind = 'text' AND image_set_item_id IS NULL "
            "AND image_set_generation_id IS NULL AND image_set_generation_item_id IS NULL) OR "
            "(kind IN ('image','local_composition') AND image_set_item_id IS NOT NULL "
            "AND image_set_generation_id IS NOT NULL AND image_set_generation_item_id IS NOT NULL)))",
        )
        batch.drop_constraint("ck_initial_item", type_="check")
        batch.create_check_constraint("ck_initial_item",
                                      "purpose != 'initial' OR item_id IS NOT NULL "
                                      "OR image_set_generation_item_id IS NOT NULL")
    op.create_index("ix_execution_operations_image_set_generation_id", "execution_operations",
                    ["image_set_generation_id"])
    op.create_index("uq_image_set_item_active_operation", "execution_operations", ["image_set_item_id"], unique=True,
                    postgresql_where=sa.text("state IN ('queued','running') AND image_set_item_id IS NOT NULL"),
                    sqlite_where=sa.text("state IN ('queued','running') AND image_set_item_id IS NOT NULL"))
    op.create_index("uq_image_set_item_initial_operation", "execution_operations", ["image_set_generation_item_id"],
                    unique=True, postgresql_where=sa.text("purpose = 'initial'"),
                    sqlite_where=sa.text("purpose = 'initial'"))


def _composition() -> None:
    for table, plan in (("text_layer_versions", "slot_plan_id"), ("layout_versions", None),
                        ("composition_drafts", None), ("composite_versions", "source_plan_id")):
        formal = " AND ".join(f"{column} IS NULL" for column in OWNER_COLUMNS)
        independent = formal.replace(" IS NULL", " IS NOT NULL")
        with op.batch_alter_table(table) as batch:
            for column in OWNER_COLUMNS:
                batch.add_column(sa.Column(column, sa.String(36)))
            for column in ("task_id", "item_id", *([plan] if plan else [])):
                batch.alter_column(column, existing_type=sa.String(36), nullable=True)
            batch.create_foreign_key(f"fk_{table}_image_set", "image_set_generation_items",
                                     POSITION_COLUMNS, POSITION_TARGETS, ondelete="RESTRICT")
            batch.create_check_constraint(
                f"ck_{table}_owner",
                f"(task_id IS NOT NULL AND item_id IS NOT NULL AND {formal}"
                + (f" AND {plan} IS NOT NULL" if plan else "")
                + f") OR (task_id IS NULL AND item_id IS NULL AND {independent}"
                + (f" AND {plan} IS NULL" if plan else "") + ")",
            )
            if table == "composite_versions":
                batch.create_unique_constraint("uq_image_set_item_composite_version",
                                               ["image_set_item_id", "version_no"])


def _guards() -> None:
    op.execute("""
    CREATE FUNCTION image_set_generation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE changed jsonb;
    BEGIN
      IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'image_set_generation_protected' USING ERRCODE='23514';
      END IF;
      IF TG_OP='UPDATE' THEN
        IF TG_TABLE_NAME IN ('image_set_items','composite_download_events','composite_download_states') THEN
          RAISE EXCEPTION 'image_set_version_immutable' USING ERRCODE='23514';
        ELSIF TG_TABLE_NAME='image_set_generations' THEN
          changed := to_jsonb(NEW) - ARRAY['state','row_version','status_version','cancel_requested_at'];
          IF changed IS DISTINCT FROM
              to_jsonb(OLD) - ARRAY['state','row_version','status_version','cancel_requested_at']
            OR (OLD.cancel_requested_at IS NOT NULL
                AND NEW.cancel_requested_at IS DISTINCT FROM OLD.cancel_requested_at)
            OR (OLD.state='cancelled' AND NEW.state<>'cancelled') THEN
            RAISE EXCEPTION 'image_set_generation_immutable' USING ERRCODE='23514';
          END IF;
        ELSIF TG_TABLE_NAME='image_set_generation_items' THEN
          IF to_jsonb(NEW) - 'latest_operation_id' IS DISTINCT FROM to_jsonb(OLD) - 'latest_operation_id' THEN
            RAISE EXCEPTION 'image_set_generation_item_immutable' USING ERRCODE='23514';
          END IF;
        END IF;
      END IF;
      IF TG_TABLE_NAME='image_set_generation_items' THEN
        IF NEW.latest_operation_id IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM execution_operations o WHERE o.id=NEW.latest_operation_id
            AND o.image_set_generation_item_id=NEW.id) THEN
          RAISE EXCEPTION 'image_set_generation_operation_owner' USING ERRCODE='23514';
        END IF;
      ELSIF TG_TABLE_NAME='composite_download_events' THEN
        IF NOT EXISTS (SELECT 1 FROM composite_versions c JOIN execution_artifacts a ON a.id=c.artifact_id
          WHERE c.id=NEW.composite_id AND a.sha256=NEW.sha256 AND a.byte_size=NEW.byte_size) THEN
          RAISE EXCEPTION 'composite_download_version_mismatch' USING ERRCODE='23514';
        END IF;
      ELSIF TG_TABLE_NAME='composite_download_states' THEN
        IF NOT EXISTS (SELECT 1 FROM composite_download_events e WHERE e.id=NEW.first_event_id
          AND e.composite_id=NEW.composite_id AND e.created_at=NEW.first_completed_at) THEN
          RAISE EXCEPTION 'composite_first_download_mismatch' USING ERRCODE='23514';
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)
    for table in ("image_set_items", "image_set_generations", "image_set_generation_items",
                  "composite_download_events", "composite_download_states"):
        op.execute(f"CREATE TRIGGER image_set_generation_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION image_set_generation_guard()")
    _composition_guards()


def _composition_guards() -> None:
    # Keep the 0036 prototype/mask validator intact. The additional validator owns only independent image-set rows.
    op.execute("""
    CREATE FUNCTION image_set_composition_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE base_op execution_operations; base_record execution_artifacts; output_record execution_artifacts;
            accepted_language text;
    BEGIN
      IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND TG_TABLE_NAME<>'composition_drafts') THEN
        RAISE EXCEPTION 'composition_version_immutable' USING ERRCODE='23514';
      END IF;
      IF TG_OP='UPDATE' AND (
        NEW.image_set_id IS DISTINCT FROM OLD.image_set_id
        OR NEW.image_set_item_id IS DISTINCT FROM OLD.image_set_item_id
        OR NEW.image_set_generation_id IS DISTINCT FROM OLD.image_set_generation_id
        OR NEW.image_set_generation_item_id IS DISTINCT FROM OLD.image_set_generation_item_id) THEN
        RAISE EXCEPTION 'composition_owner_immutable' USING ERRCODE='23514';
      END IF;
      IF NEW.image_set_id IS NULL THEN RETURN NEW; END IF;
      SELECT CASE language WHEN 'zh' THEN 'zh-CN' WHEN 'ms' THEN 'ms-MY' WHEN 'id' THEN 'id-ID' ELSE 'fil-PH' END
        INTO accepted_language FROM image_set_generations WHERE id=NEW.image_set_generation_id;
      IF TG_TABLE_NAME='text_layer_versions' THEN
        IF NEW.content_language IS DISTINCT FROM accepted_language OR (NEW.parent_id IS NOT NULL AND NOT EXISTS (
          SELECT 1 FROM text_layer_versions t WHERE t.id=NEW.parent_id
            AND t.image_set_generation_item_id=NEW.image_set_generation_item_id)) THEN
          RAISE EXCEPTION 'image_set_text_owner' USING ERRCODE='23514';
        END IF;
      ELSIF TG_TABLE_NAME='layout_versions' THEN
        IF NEW.parent_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM layout_versions l WHERE l.id=NEW.parent_id
          AND l.image_set_generation_item_id=NEW.image_set_generation_item_id) THEN
          RAISE EXCEPTION 'image_set_layout_parent_owner' USING ERRCODE='23514';
        END IF;
      ELSE
        SELECT * INTO base_record FROM execution_artifacts WHERE id=NEW.base_artifact_id;
        SELECT o.* INTO base_op FROM execution_operations o JOIN execution_attempts a ON a.operation_id=o.id
          WHERE a.id=base_record.attempt_id;
        IF base_record.asset_kind IS DISTINCT FROM 'base_image'
          OR base_op.image_set_generation_item_id IS DISTINCT FROM NEW.image_set_generation_item_id THEN
          RAISE EXCEPTION 'image_set_composition_base_owner' USING ERRCODE='23514';
        END IF;
        IF NEW.parent_composite_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM composite_versions c
          WHERE c.id=NEW.parent_composite_id AND c.image_set_generation_item_id=NEW.image_set_generation_item_id
            AND c.base_artifact_id=NEW.base_artifact_id) THEN
          RAISE EXCEPTION 'image_set_composition_parent_owner' USING ERRCODE='23514';
        END IF;
        IF TG_TABLE_NAME='composition_drafts' THEN
          IF NEW.content_language IS DISTINCT FROM accepted_language THEN
            RAISE EXCEPTION 'image_set_composition_language' USING ERRCODE='23514';
          END IF;
          IF TG_OP='UPDATE' AND (OLD.accepted_operation_id IS NOT NULL
            OR NEW.base_artifact_id IS DISTINCT FROM OLD.base_artifact_id
            OR NEW.parent_composite_id IS DISTINCT FROM OLD.parent_composite_id
            OR NEW.template_version_id IS DISTINCT FROM OLD.template_version_id
            OR NEW.content_language IS DISTINCT FROM OLD.content_language) THEN
            RAISE EXCEPTION 'composition_draft_identity_immutable' USING ERRCODE='23514';
          END IF;
          IF NEW.accepted_operation_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM execution_operations o
            WHERE o.id=NEW.accepted_operation_id AND o.kind='local_composition'
              AND o.image_set_generation_item_id=NEW.image_set_generation_item_id) THEN
            RAISE EXCEPTION 'image_set_composition_draft_operation' USING ERRCODE='23514';
          END IF;
        ELSE
          SELECT * INTO output_record FROM execution_artifacts WHERE id=NEW.artifact_id;
          IF output_record.asset_kind IS DISTINCT FROM 'composite_image'
            OR output_record.sha256 IS DISTINCT FROM NEW.output_sha256
            OR output_record.attempt_id IS DISTINCT FROM NEW.execution_attempt_id
            OR base_record.attempt_id IS DISTINCT FROM NEW.origin_base_attempt_id
            OR NOT EXISTS (SELECT 1 FROM execution_attempts a JOIN execution_operations o ON o.id=a.operation_id
              WHERE a.id=NEW.execution_attempt_id AND o.image_set_generation_item_id=NEW.image_set_generation_item_id)
            OR NOT EXISTS (SELECT 1 FROM text_layer_versions t WHERE t.id=NEW.text_layer_version_id
              AND t.image_set_generation_item_id=NEW.image_set_generation_item_id)
            OR NOT EXISTS (SELECT 1 FROM layout_versions l WHERE l.id=NEW.layout_version_id
              AND l.image_set_generation_item_id=NEW.image_set_generation_item_id) THEN
            RAISE EXCEPTION 'image_set_composition_output_owner' USING ERRCODE='23514';
          END IF;
          IF NEW.is_original_composite AND (NEW.origin_base_attempt_id<>NEW.execution_attempt_id OR NOT EXISTS (
            SELECT 1 FROM execution_attempts a JOIN execution_operations o ON o.id=a.operation_id
            WHERE a.id=NEW.execution_attempt_id AND o.purpose='initial')) THEN
            RAISE EXCEPTION 'image_set_composition_original_provenance' USING ERRCODE='23514';
          END IF;
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)
    for table in ("text_layer_versions", "layout_versions", "composition_drafts", "composite_versions"):
        op.execute(f"DROP TRIGGER m102_guard ON {table}")
        op.execute(f"CREATE TRIGGER m102_guard BEFORE INSERT OR UPDATE ON {table} "
                   "FOR EACH ROW WHEN (NEW.image_set_id IS NULL) EXECUTE FUNCTION m102_composition_guard()")
        op.execute(f"CREATE TRIGGER image_set_composition_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION image_set_composition_guard()")


def downgrade() -> None:
    raise RuntimeError("Retain accepted image rounds, layered versions and download history; use compatible rollback")
