"""Image revisions and audited feedback with independent per-round selections."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261202_0041"
down_revision = "20261202_0040"
branch_labels = None
depends_on = None


def _record() -> list[sa.Column]:
    return [sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)]


def _reference(name: str, table: str, *, nullable: bool = False, primary_key: bool = False) -> sa.Column:
    return sa.Column(name, sa.String(36), sa.ForeignKey(f"{table}.id", ondelete="RESTRICT"),
                     nullable=nullable, primary_key=primary_key)


def upgrade() -> None:
    with op.batch_alter_table("image_set_generations") as batch:
        batch.add_column(sa.Column("kind", sa.String(16), nullable=False, server_default="whole"))
        batch.add_column(sa.Column("source_composite_id", sa.String(36)))
        batch.create_foreign_key("fk_image_set_generation_source", "composite_versions", ["source_composite_id"],
                                 ["id"], ondelete="RESTRICT")
        batch.create_check_constraint("ck_image_set_generation_kind",
                                      "(kind = 'whole' AND source_composite_id IS NULL) OR "
                                      "(kind = 'single_revision' AND source_composite_id IS NOT NULL)")
    op.create_table(
        "image_set_image_revision_drafts", *_record(), _reference("image_set_id", "image_sets"),
        _reference("source_composite_id", "composite_versions"), sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("selected_asset_ids_json", sa.JSON(), nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("preflight_input_sha256", sa.String(64)), sa.Column("preflight_result_json", sa.JSON()),
        _reference("accepted_operation_id", "execution_operations", nullable=True),
        sa.UniqueConstraint("accepted_operation_id"),
        sa.CheckConstraint("row_version > 0", name="ck_image_set_image_revision_version"),
    )
    op.create_index("ix_image_set_image_revision_drafts_image_set_id", "image_set_image_revision_drafts",
                    ["image_set_id"])
    for kind, owner, target in (("feedback", "composite_id", "composite_versions"),
                                ("selection", "generation_item_id", "image_set_generation_items")):
        events, states = f"image_set_{kind}_events", f"image_set_{kind}_states"
        values = (
            [sa.Column("previous_feedback", sa.String(16), nullable=False),
             sa.Column("feedback", sa.String(16), nullable=False)] if kind == "feedback" else
            [_reference("previous_composite_id", "composite_versions", nullable=True),
             _reference("composite_id", "composite_versions", nullable=True)]
        )
        event_checks = [sa.CheckConstraint("revision > 0", name=f"ck_image_set_{kind}_event_revision")]
        if kind == "feedback":
            event_checks.append(sa.CheckConstraint(
                "feedback IN ('undecided','adopted','discarded') AND "
                "previous_feedback IN ('undecided','adopted','discarded')", name="ck_image_set_feedback_event_values",
            ))
        op.create_table(events, *_record(), _reference(owner, target),
                        sa.Column("revision", sa.Integer(), nullable=False), *values,
                        sa.Column("actor_label", sa.String(160), nullable=False), sa.Column("reason", sa.Text()),
                        sa.UniqueConstraint(owner, "revision", name=f"uq_image_set_{kind}_revision"), *event_checks)
        op.create_index(f"ix_{events}_{owner}", events, [owner])
        state_value = (sa.Column("feedback", sa.String(16), nullable=False) if kind == "feedback" else
                       _reference("composite_id", "composite_versions", nullable=True))
        state_checks = [sa.CheckConstraint("row_version > 0", name=f"ck_image_set_{kind}_state_revision")]
        if kind == "feedback":
            state_checks.append(sa.CheckConstraint("feedback IN ('undecided','adopted','discarded')",
                                                    name="ck_image_set_feedback_state_value"))
        op.create_table(states, _reference(owner, target, primary_key=True), state_value,
                        sa.Column("row_version", sa.Integer(), nullable=False), _reference("last_event_id", events),
                        sa.Column("actor_label", sa.String(160), nullable=False),
                        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
                        sa.UniqueConstraint("last_event_id"), *state_checks)
    if op.get_bind().dialect.name == "postgresql":
        _revision_guards()
        _feedback_guards()
        _selection_guards()
        _audit_guards()
        _composition_lineage()


def _revision_guards() -> None:
    op.execute("""
    CREATE FUNCTION image_set_revision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE source composite_versions; target image_set_generations; accepted execution_operations;
    BEGIN
      IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'image_set_revision_protected' USING ERRCODE='23514';
      END IF;
      IF TG_TABLE_NAME='image_set_generations' THEN
        IF NEW.kind='single_revision' THEN
          SELECT * INTO source FROM composite_versions WHERE id=NEW.source_composite_id;
          SELECT * INTO target FROM image_set_generations WHERE id=source.image_set_generation_id;
          IF source.image_set_id IS DISTINCT FROM NEW.image_set_id OR target.cancel_requested_at IS NULL
            OR target.plan_version_id IS DISTINCT FROM NEW.plan_version_id
            OR target.language IS DISTINCT FROM NEW.language
            OR NEW.snapshot_json->>'source_composite_id' IS DISTINCT FROM source.id THEN
            RAISE EXCEPTION 'image_set_revision_round_source' USING ERRCODE='23514';
          END IF;
        END IF;
      ELSIF TG_TABLE_NAME='image_set_generation_items' THEN
        SELECT * INTO target FROM image_set_generations WHERE id=NEW.generation_id;
        IF target.kind='single_revision' AND NOT EXISTS (
          SELECT 1 FROM composite_versions c WHERE c.id=target.source_composite_id
            AND c.image_set_item_id=NEW.item_id AND c.image_set_id=NEW.image_set_id) THEN
          RAISE EXCEPTION 'image_set_revision_round_item' USING ERRCODE='23514';
        END IF;
      ELSE
        SELECT * INTO source FROM composite_versions WHERE id=NEW.source_composite_id;
        IF source.image_set_id IS DISTINCT FROM NEW.image_set_id THEN
          RAISE EXCEPTION 'image_set_revision_draft_owner' USING ERRCODE='23514';
        END IF;
        IF TG_OP='UPDATE' THEN
          IF OLD.accepted_operation_id IS NOT NULL
            OR NEW.id IS DISTINCT FROM OLD.id OR NEW.created_at IS DISTINCT FROM OLD.created_at
            OR NEW.image_set_id IS DISTINCT FROM OLD.image_set_id
            OR NEW.source_composite_id IS DISTINCT FROM OLD.source_composite_id
            OR NEW.row_version NOT IN (OLD.row_version, OLD.row_version+1)
            OR (NEW.row_version=OLD.row_version AND (
              NEW.prompt IS DISTINCT FROM OLD.prompt
              OR NEW.selected_asset_ids_json::jsonb IS DISTINCT FROM OLD.selected_asset_ids_json::jsonb
              OR NEW.accepted_operation_id IS DISTINCT FROM OLD.accepted_operation_id)) THEN
            RAISE EXCEPTION 'image_set_revision_draft_immutable' USING ERRCODE='23514';
          END IF;
        END IF;
        IF NEW.accepted_operation_id IS NOT NULL THEN
          SELECT * INTO accepted FROM execution_operations WHERE id=NEW.accepted_operation_id;
          IF accepted.image_set_id IS DISTINCT FROM NEW.image_set_id
            OR accepted.image_set_item_id IS DISTINCT FROM source.image_set_item_id
            OR accepted.kind IS DISTINCT FROM 'image' OR accepted.purpose IS DISTINCT FROM 'revision'
            OR accepted.input_snapshot_json->>'source_composite_id' IS DISTINCT FROM NEW.source_composite_id THEN
            RAISE EXCEPTION 'image_set_revision_draft_operation' USING ERRCODE='23514';
          END IF;
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)
    op.execute("CREATE TRIGGER image_set_revision_guard BEFORE INSERT OR UPDATE OR DELETE "
               "ON image_set_image_revision_drafts FOR EACH ROW EXECUTE FUNCTION image_set_revision_guard()")
    for table in ("image_set_generations", "image_set_generation_items"):
        op.execute(f"CREATE TRIGGER image_set_revision_guard BEFORE INSERT ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION image_set_revision_guard()")


def _feedback_guards() -> None:
    op.execute("""
    CREATE FUNCTION image_set_feedback_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE root_id text; current_version integer; current_feedback text; entry image_set_feedback_events;
    BEGIN
      IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND TG_TABLE_NAME='image_set_feedback_events') THEN
        RAISE EXCEPTION 'image_set_feedback_protected' USING ERRCODE='23514';
      END IF;
      SELECT image_set_id INTO root_id FROM composite_versions WHERE id=NEW.composite_id;
      IF root_id IS NULL THEN
        RAISE EXCEPTION 'image_set_feedback_owner' USING ERRCODE='23514';
      END IF;
      PERFORM 1 FROM image_sets WHERE id=root_id FOR UPDATE;
      IF TG_TABLE_NAME='image_set_feedback_events' THEN
        SELECT row_version, feedback INTO current_version, current_feedback
          FROM image_set_feedback_states WHERE composite_id=NEW.composite_id;
        IF NEW.revision<>coalesce(current_version,0)+1
          OR NEW.previous_feedback IS DISTINCT FROM coalesce(current_feedback,'undecided') THEN
          RAISE EXCEPTION 'image_set_feedback_event_order' USING ERRCODE='23514';
        END IF;
      ELSE
        IF (TG_OP='INSERT' AND NEW.row_version<>1) OR (TG_OP='UPDATE' AND (
          NEW.composite_id IS DISTINCT FROM OLD.composite_id OR NEW.row_version<>OLD.row_version+1)) THEN
          RAISE EXCEPTION 'image_set_feedback_state_order' USING ERRCODE='23514';
        END IF;
        SELECT * INTO entry FROM image_set_feedback_events WHERE id=NEW.last_event_id;
        IF NOT FOUND OR entry.composite_id IS DISTINCT FROM NEW.composite_id
          OR entry.revision IS DISTINCT FROM NEW.row_version OR entry.feedback IS DISTINCT FROM NEW.feedback
          OR entry.actor_label IS DISTINCT FROM NEW.actor_label OR entry.created_at IS DISTINCT FROM NEW.updated_at
          OR (TG_OP='UPDATE' AND entry.previous_feedback IS DISTINCT FROM OLD.feedback) THEN
          RAISE EXCEPTION 'image_set_feedback_state_event' USING ERRCODE='23514';
        END IF;
        IF NEW.feedback<>'adopted' AND EXISTS (
          SELECT 1 FROM image_set_selection_states s WHERE s.composite_id=NEW.composite_id) THEN
          RAISE EXCEPTION 'image_set_selected_feedback' USING ERRCODE='23514';
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)
    for table in ("image_set_feedback_events", "image_set_feedback_states"):
        op.execute(f"CREATE TRIGGER image_set_feedback_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION image_set_feedback_guard()")


def _selection_guards() -> None:
    op.execute("""
    CREATE FUNCTION image_set_selection_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE root_id text; current_version integer; current_composite text; entry image_set_selection_events;
    BEGIN
      IF TG_OP='DELETE' OR (TG_OP='UPDATE' AND TG_TABLE_NAME='image_set_selection_events') THEN
        RAISE EXCEPTION 'image_set_selection_protected' USING ERRCODE='23514';
      END IF;
      SELECT image_set_id INTO root_id FROM image_set_generation_items WHERE id=NEW.generation_item_id;
      IF root_id IS NULL THEN
        RAISE EXCEPTION 'image_set_selection_owner' USING ERRCODE='23514';
      END IF;
      PERFORM 1 FROM image_sets WHERE id=root_id FOR UPDATE;
      IF NEW.composite_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM composite_versions c JOIN image_set_feedback_states f ON f.composite_id=c.id
          WHERE c.id=NEW.composite_id AND c.image_set_generation_item_id=NEW.generation_item_id
            AND f.feedback='adopted') THEN
        RAISE EXCEPTION 'image_set_selection_candidate' USING ERRCODE='23514';
      END IF;
      IF TG_TABLE_NAME='image_set_selection_events' THEN
        SELECT row_version, composite_id INTO current_version, current_composite
          FROM image_set_selection_states WHERE generation_item_id=NEW.generation_item_id;
        IF NEW.revision<>coalesce(current_version,0)+1
          OR NEW.previous_composite_id IS DISTINCT FROM current_composite THEN
          RAISE EXCEPTION 'image_set_selection_event_order' USING ERRCODE='23514';
        END IF;
      ELSE
        IF (TG_OP='INSERT' AND NEW.row_version<>1) OR (TG_OP='UPDATE' AND (
          NEW.generation_item_id IS DISTINCT FROM OLD.generation_item_id OR NEW.row_version<>OLD.row_version+1)) THEN
          RAISE EXCEPTION 'image_set_selection_state_order' USING ERRCODE='23514';
        END IF;
        SELECT * INTO entry FROM image_set_selection_events WHERE id=NEW.last_event_id;
        IF NOT FOUND OR entry.generation_item_id IS DISTINCT FROM NEW.generation_item_id
          OR entry.revision IS DISTINCT FROM NEW.row_version OR entry.composite_id IS DISTINCT FROM NEW.composite_id
          OR entry.actor_label IS DISTINCT FROM NEW.actor_label OR entry.created_at IS DISTINCT FROM NEW.updated_at
          OR (TG_OP='UPDATE' AND entry.previous_composite_id IS DISTINCT FROM OLD.composite_id) THEN
          RAISE EXCEPTION 'image_set_selection_state_event' USING ERRCODE='23514';
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)
    for table in ("image_set_selection_events", "image_set_selection_states"):
        op.execute(f"CREATE TRIGGER image_set_selection_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION image_set_selection_guard()")


def _audit_guards() -> None:
    op.execute("""
    CREATE FUNCTION image_set_result_audit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_TABLE_NAME='image_set_feedback_events' THEN
        IF NOT EXISTS (SELECT 1 FROM image_set_feedback_states s
          WHERE s.composite_id=NEW.composite_id AND s.row_version>=NEW.revision) THEN
          RAISE EXCEPTION 'image_set_feedback_orphan_event' USING ERRCODE='23514';
        END IF;
      ELSIF NOT EXISTS (SELECT 1 FROM image_set_selection_states s
        WHERE s.generation_item_id=NEW.generation_item_id AND s.row_version>=NEW.revision) THEN
        RAISE EXCEPTION 'image_set_selection_orphan_event' USING ERRCODE='23514';
      END IF;
      RETURN NEW;
    END $$;
    """)
    for table in ("image_set_feedback_events", "image_set_selection_events"):
        op.execute(f"CREATE CONSTRAINT TRIGGER image_set_result_audit_guard AFTER INSERT ON {table} "
                   "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION image_set_result_audit_guard()")


def _composition_lineage() -> None:
    op.execute("""
    CREATE FUNCTION image_set_revision_parent_allowed(position_id text, base_id text, parent_id text)
    RETURNS boolean LANGUAGE sql STABLE AS $$
      SELECT EXISTS (
        SELECT 1 FROM execution_artifacts b JOIN execution_attempts a ON a.id=b.attempt_id
        JOIN execution_operations o ON o.id=a.operation_id
        JOIN image_set_generations g ON g.id=o.image_set_generation_id
        JOIN composite_versions p ON p.id=parent_id
        WHERE b.id=base_id AND b.asset_kind='base_image'
          AND o.image_set_generation_item_id=position_id AND o.kind='image' AND o.purpose='revision'
          AND p.image_set_id=o.image_set_id AND p.image_set_item_id=o.image_set_item_id
          AND o.input_snapshot_json->>'source_composite_id'=p.id
          AND o.input_snapshot_json->'source_base'->>'id'=p.base_artifact_id
          AND (p.image_set_generation_item_id=position_id
               OR (g.kind='single_revision' AND g.source_composite_id=p.id))
      )
    $$;
    CREATE FUNCTION image_set_revision_layer_allowed(position_id text, parent_id text, layer_kind text)
    RETURNS boolean LANGUAGE sql STABLE AS $$
      SELECT EXISTS (
        SELECT 1 FROM execution_operations o
        JOIN image_set_generations g ON g.id=o.image_set_generation_id
        JOIN composite_versions p ON p.id=o.input_snapshot_json->>'source_composite_id'
        WHERE o.image_set_generation_item_id=position_id AND o.kind='image' AND o.purpose='revision'
          AND p.image_set_id=o.image_set_id AND p.image_set_item_id=o.image_set_item_id
          AND g.kind='single_revision' AND g.source_composite_id=p.id
          AND ((layer_kind='text' AND p.text_layer_version_id=parent_id
            AND o.input_snapshot_json->'composition'->>'parent_text_layer_id'=parent_id)
            OR (layer_kind='layout' AND p.layout_version_id=parent_id
            AND o.input_snapshot_json->'composition'->>'parent_layout_id'=parent_id))
      )
    $$;
    """)
    # Change only the three independent-image lineage clauses. Refuse unexpected predecessor DDL.
    # The separate prototype m102_composition_guard definition is deliberately untouched.
    definition = op.get_bind().scalar(sa.text(
        "SELECT pg_get_functiondef('image_set_composition_guard()'::regprocedure)"
    ))
    replacements = {
        "AND t.image_set_generation_item_id=NEW.image_set_generation_item_id)) THEN":
            "AND (t.image_set_generation_item_id=NEW.image_set_generation_item_id OR "
            "image_set_revision_layer_allowed(NEW.image_set_generation_item_id, NEW.parent_id, 'text')))) THEN",
        "IF NEW.parent_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM layout_versions l WHERE l.id=NEW.parent_id\n"
        "          AND l.image_set_generation_item_id=NEW.image_set_generation_item_id) THEN":
            "IF NEW.parent_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM layout_versions l WHERE l.id=NEW.parent_id\n"
            "          AND (l.image_set_generation_item_id=NEW.image_set_generation_item_id OR "
            "image_set_revision_layer_allowed(NEW.image_set_generation_item_id, NEW.parent_id, 'layout'))) THEN",
        "WHERE c.id=NEW.parent_composite_id AND c.image_set_generation_item_id=NEW.image_set_generation_item_id\n"
        "            AND c.base_artifact_id=NEW.base_artifact_id) THEN":
            "WHERE c.id=NEW.parent_composite_id AND ((c.image_set_generation_item_id="
            "NEW.image_set_generation_item_id AND c.base_artifact_id=NEW.base_artifact_id) OR "
            "(TG_TABLE_NAME='composite_versions' AND image_set_revision_parent_allowed("
            "NEW.image_set_generation_item_id, NEW.base_artifact_id, NEW.parent_composite_id)))) THEN",
    }
    for before, after in replacements.items():
        if definition.count(before) != 1:
            raise RuntimeError("Unexpected 0040 image-set composition guard; preserve it for review")
        definition = definition.replace(before, after)
    op.execute(definition)


def downgrade() -> None:
    raise RuntimeError("Retain image revisions, version feedback and explicit selections; use compatible rollback")
