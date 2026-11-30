"""Versioned local composition, preserving every existing execution record.

Revision ID: 20261124_0035
Revises: 20261124_0034
"""
from alembic import op

revision = "20261124_0035"
down_revision = "20261124_0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table_sql = """
CREATE TABLE font_versions (
	storage_path TEXT NOT NULL,
	sha256 VARCHAR(64) NOT NULL,
	byte_size INTEGER NOT NULL,
	face_index INTEGER NOT NULL,
	format VARCHAR(16) NOT NULL,
	source_ref VARCHAR(255) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_font_bytes_face UNIQUE (sha256, face_index)
);

CREATE TABLE composition_template_versions (
	template_key VARCHAR(80) NOT NULL,
	version INTEGER NOT NULL,
	schema_version INTEGER NOT NULL,
	font_version_id VARCHAR(36) NOT NULL,
	defaults_json JSON NOT NULL,
	parameter_schema_json JSON NOT NULL,
	sha256 VARCHAR(64) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_composition_template_version UNIQUE (template_key, version),
	FOREIGN KEY(font_version_id) REFERENCES font_versions (id) ON DELETE RESTRICT
);

CREATE TABLE text_layer_versions (
	task_id VARCHAR(36) NOT NULL,
	item_id VARCHAR(36) NOT NULL,
	slot_plan_id VARCHAR(36) NOT NULL,
	parent_id VARCHAR(36),
	content_language VARCHAR(16) NOT NULL,
	source_copy_json JSON NOT NULL,
	printable_blocks_json JSON NOT NULL,
	content_sha256 VARCHAR(64) NOT NULL,
	confirmed_at TIMESTAMP WITH TIME ZONE NOT NULL,
	confirmed_by_label VARCHAR(160) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT ck_layer_language CHECK (content_language IN ('zh-CN','ms-MY','id-ID','fil-PH')),
	FOREIGN KEY(task_id) REFERENCES production_tasks (id) ON DELETE RESTRICT,
	FOREIGN KEY(item_id) REFERENCES production_items (id) ON DELETE RESTRICT,
	FOREIGN KEY(slot_plan_id) REFERENCES slot_plans (id) ON DELETE RESTRICT,
	FOREIGN KEY(parent_id) REFERENCES text_layer_versions (id) ON DELETE RESTRICT
);

CREATE TABLE layout_versions (
	task_id VARCHAR(36) NOT NULL,
	item_id VARCHAR(36) NOT NULL,
	parent_id VARCHAR(36),
	template_version_id VARCHAR(36) NOT NULL,
	output_spec_json JSON NOT NULL,
	resolved_params_json JSON NOT NULL,
	renderer_config_json JSON NOT NULL,
	sha256 VARCHAR(64) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(task_id) REFERENCES production_tasks (id) ON DELETE RESTRICT,
	FOREIGN KEY(item_id) REFERENCES production_items (id) ON DELETE RESTRICT,
	FOREIGN KEY(parent_id) REFERENCES layout_versions (id) ON DELETE RESTRICT,
	FOREIGN KEY(template_version_id) REFERENCES composition_template_versions (id) ON DELETE RESTRICT
);

CREATE TABLE composite_versions (
	task_id VARCHAR(36) NOT NULL,
	item_id VARCHAR(36) NOT NULL,
	artifact_id VARCHAR(36) NOT NULL,
	base_artifact_id VARCHAR(36) NOT NULL,
	text_layer_version_id VARCHAR(36) NOT NULL,
	layout_version_id VARCHAR(36) NOT NULL,
	parent_composite_id VARCHAR(36),
	execution_attempt_id VARCHAR(36) NOT NULL,
	origin_base_attempt_id VARCHAR(36) NOT NULL,
	source_plan_id VARCHAR(36) NOT NULL,
	input_sha256 VARCHAR(64) NOT NULL,
	output_sha256 VARCHAR(64) NOT NULL,
	version_no INTEGER NOT NULL,
	is_original_composite BOOLEAN NOT NULL,
	layout_report_json JSON NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_item_composite_version UNIQUE (item_id, version_no),
	FOREIGN KEY(task_id) REFERENCES production_tasks (id) ON DELETE RESTRICT,
	FOREIGN KEY(item_id) REFERENCES production_items (id) ON DELETE RESTRICT,
	UNIQUE (artifact_id),
	FOREIGN KEY(artifact_id) REFERENCES execution_artifacts (id) ON DELETE RESTRICT,
	FOREIGN KEY(base_artifact_id) REFERENCES execution_artifacts (id) ON DELETE RESTRICT,
	FOREIGN KEY(text_layer_version_id)
      REFERENCES text_layer_versions (id) ON DELETE RESTRICT,
	FOREIGN KEY(layout_version_id) REFERENCES layout_versions (id) ON DELETE RESTRICT,
	FOREIGN KEY(parent_composite_id) REFERENCES composite_versions (id) ON DELETE RESTRICT,
	FOREIGN KEY(execution_attempt_id) REFERENCES execution_attempts (id) ON DELETE RESTRICT,
	FOREIGN KEY(origin_base_attempt_id) REFERENCES execution_attempts (id) ON DELETE RESTRICT,
	FOREIGN KEY(source_plan_id) REFERENCES plan_snapshots (id) ON DELETE RESTRICT
);

CREATE INDEX ix_composite_versions_task_id ON composite_versions (task_id);

CREATE UNIQUE INDEX uq_original_composite_attempt ON composite_versions (execution_attempt_id)
WHERE is_original_composite;

CREATE TABLE composition_drafts (
	task_id VARCHAR(36) NOT NULL,
	item_id VARCHAR(36) NOT NULL,
	base_artifact_id VARCHAR(36) NOT NULL,
	parent_composite_id VARCHAR(36),
	copy_json JSON NOT NULL,
	content_language VARCHAR(16) NOT NULL,
	template_version_id VARCHAR(36) NOT NULL,
	params_json JSON NOT NULL,
	row_version INTEGER NOT NULL,
	preflight_input_sha256 VARCHAR(64),
	preflight_result_json JSON,
	accepted_operation_id VARCHAR(36),
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(task_id) REFERENCES production_tasks (id) ON DELETE RESTRICT,
	FOREIGN KEY(item_id) REFERENCES production_items (id) ON DELETE RESTRICT,
	FOREIGN KEY(base_artifact_id) REFERENCES execution_artifacts (id) ON DELETE RESTRICT,
	FOREIGN KEY(parent_composite_id) REFERENCES composite_versions (id) ON DELETE RESTRICT,
	FOREIGN KEY(template_version_id) REFERENCES composition_template_versions (id) ON DELETE RESTRICT,
	FOREIGN KEY(accepted_operation_id) REFERENCES execution_operations (id) ON DELETE RESTRICT
);

CREATE INDEX ix_composition_drafts_item_id ON composition_drafts (item_id);

CREATE INDEX ix_composition_drafts_task_id ON composition_drafts (task_id);
    """
    for statement in table_sql.split(";"):
        if statement.strip():
            op.execute(statement)
    if op.get_bind().dialect.name != "postgresql":
        # SQLite remains a local regression target; PostgreSQL owns the trigger guarantees.
        with op.batch_alter_table("execution_stages") as batch:
            batch.drop_constraint("ck_stage_kind", type_="check")
            batch.create_check_constraint("ck_stage_kind", "kind IN ('model_text','model_image','local_store',"
                                          "'local_parse','local_render_legacy','local_compose')")
        with op.batch_alter_table("production_tasks") as batch:
            batch.drop_constraint("ck_prototype_state", type_="check")
            batch.create_check_constraint("ck_prototype_state", "business_state IN ('draft',"
                "'awaiting_generation_confirmation','generating','needs_attention','cancelling','cancelled',"
                "'awaiting_output_confirmation','revising')")
        return
    _guards()


def _guards() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
    ALTER TABLE execution_stages DROP CONSTRAINT ck_stage_kind;
    ALTER TABLE execution_stages ADD CONSTRAINT ck_stage_kind CHECK
      (kind IN ('model_text','model_image','local_store','local_parse','local_render_legacy','local_compose'));
    ALTER TABLE production_tasks DROP CONSTRAINT ck_prototype_state;
    ALTER TABLE production_tasks ADD CONSTRAINT ck_prototype_state CHECK (business_state IN
      ('draft','awaiting_generation_confirmation','generating','needs_attention','cancelling','cancelled',
       'awaiting_output_confirmation','revising'));
    CREATE FUNCTION m102_composition_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
            AND c.base_artifact_id=NEW.base_artifact_id) THEN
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
    for table in ("font_versions", "composition_template_versions", "text_layer_versions", "layout_versions",
                  "composite_versions", "composition_drafts"):
        op.execute(f"CREATE TRIGGER m102_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION m102_composition_guard()")


def downgrade() -> None:
    raise RuntimeError("Retain composition/ledger evidence; no compatible downgrade build")
