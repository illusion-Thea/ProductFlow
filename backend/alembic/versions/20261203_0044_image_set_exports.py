"""Immutable local delivery variants and per-transfer download provenance."""

import sqlalchemy as sa

from alembic import op

revision = "20261203_0044"
down_revision = "20261203_0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "image_set_export_variants",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("image_set_id", sa.String(36), sa.ForeignKey("image_sets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column(
            "composite_id", sa.String(36), sa.ForeignKey("composite_versions.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "source_artifact_id",
            sa.String(36),
            sa.ForeignKey("execution_artifacts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("spec_id", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("transform_version", sa.String(64), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.UniqueConstraint("composite_id", "spec_id", "transform_version", name="uq_image_set_export_transform"),
        sa.CheckConstraint(
            "spec_id IN (800,1200) AND width=spec_id AND height=spec_id", name="ck_image_set_export_size"
        ),
        sa.CheckConstraint("byte_size > 0 AND byte_size <= 26214400", name="ck_image_set_export_bytes"),
    )
    for column in ("image_set_id", "composite_id"):
        op.create_index(f"ix_image_set_export_variants_{column}", "image_set_export_variants", [column])
    with op.batch_alter_table("composite_download_events") as batch:
        batch.add_column(sa.Column("export_variant_id", sa.String(36), nullable=True))
        batch.add_column(sa.Column("transfer_id", sa.String(36), nullable=True))
        batch.create_foreign_key(
            "fk_download_export_variant",
            "image_set_export_variants",
            ["export_variant_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_check_constraint(
            "ck_download_export_transfer", "export_variant_id IS NULL OR transfer_id IS NOT NULL"
        )
    for name, columns, condition in (
        ("uq_download_original_transfer", ["transfer_id", "composite_id"], "export_variant_id IS NULL"),
        ("uq_download_export_transfer", ["transfer_id", "export_variant_id"], "export_variant_id IS NOT NULL"),
    ):
        op.create_index(
            name,
            "composite_download_events",
            columns,
            unique=True,
            postgresql_where=sa.text(condition),
            sqlite_where=sa.text(condition),
        )
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
    CREATE FUNCTION image_set_export_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'export evidence is immutable'; END IF;
      IF NOT EXISTS (
        SELECT 1 FROM composite_versions c JOIN execution_artifacts a ON a.id=c.artifact_id
        WHERE c.id=NEW.composite_id AND c.image_set_id=NEW.image_set_id AND c.artifact_id=NEW.source_artifact_id
          AND c.output_sha256=NEW.source_sha256 AND a.sha256=NEW.source_sha256 AND a.availability='available'
          AND a.width=a.height AND a.width>=NEW.spec_id
      ) THEN RAISE EXCEPTION 'invalid export source'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER image_set_export_guard BEFORE INSERT OR UPDATE OR DELETE ON image_set_export_variants
      FOR EACH ROW EXECUTE FUNCTION image_set_export_guard();
    DROP TRIGGER image_set_generation_guard ON composite_download_events;
    CREATE FUNCTION image_set_download_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP <> 'INSERT' THEN RAISE EXCEPTION 'download evidence is immutable'; END IF;
      IF NEW.export_variant_id IS NULL THEN
        IF NOT EXISTS (SELECT 1 FROM composite_versions c JOIN execution_artifacts a ON a.id=c.artifact_id
          WHERE c.id=NEW.composite_id AND c.output_sha256=NEW.sha256 AND a.sha256=NEW.sha256
            AND a.byte_size=NEW.byte_size) THEN RAISE EXCEPTION 'invalid original download'; END IF;
      ELSE
        IF NOT EXISTS (SELECT 1 FROM image_set_export_variants v WHERE v.id=NEW.export_variant_id
          AND v.composite_id=NEW.composite_id AND v.sha256=NEW.sha256 AND v.byte_size=NEW.byte_size)
          THEN RAISE EXCEPTION 'invalid export download'; END IF;
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER image_set_download_guard BEFORE INSERT OR UPDATE OR DELETE ON composite_download_events
      FOR EACH ROW EXECUTE FUNCTION image_set_download_guard();
    """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT count(*) FROM image_set_export_variants")) or bind.scalar(
        sa.text(
            "SELECT count(*) FROM composite_download_events "
            "WHERE transfer_id IS NOT NULL OR export_variant_id IS NOT NULL"
        )
    ):
        raise RuntimeError("Export/download evidence exists; retain revision 0044 and roll back application code only.")
    if bind.dialect.name == "postgresql":
        op.execute("""
        DROP TRIGGER image_set_download_guard ON composite_download_events;
        DROP FUNCTION image_set_download_guard();
        CREATE TRIGGER image_set_generation_guard BEFORE INSERT OR UPDATE OR DELETE ON composite_download_events
          FOR EACH ROW EXECUTE FUNCTION image_set_generation_guard();
        DROP TRIGGER image_set_export_guard ON image_set_export_variants;
        DROP FUNCTION image_set_export_guard();
        """)
    op.drop_index("uq_download_original_transfer", table_name="composite_download_events")
    op.drop_index("uq_download_export_transfer", table_name="composite_download_events")
    with op.batch_alter_table("composite_download_events") as batch:
        batch.drop_constraint("ck_download_export_transfer", type_="check")
        batch.drop_constraint("fk_download_export_variant", type_="foreignkey")
        batch.drop_column("transfer_id")
        batch.drop_column("export_variant_id")
    op.drop_table("image_set_export_variants")
