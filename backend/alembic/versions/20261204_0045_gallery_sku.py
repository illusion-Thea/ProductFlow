"""Add optional gallery SKU classification without changing source assets."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261204_0045"
down_revision = "20261203_0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # An early SKU-only branch also used 0044. Its version marker does not prove
    # the export prerequisite ran; refuse before changing any historical data.
    if not op.get_context().as_sql:
        inspector = sa.inspect(op.get_bind())
        if not inspector.has_table("image_set_export_variants") or not {
            "export_variant_id", "transfer_id",
        }.issubset(column["name"] for column in inspector.get_columns("composite_download_events")):
            raise RuntimeError(
                "Revision 0045 requires the export schema from 20261203_0044. "
                "A legacy SKU-only 0044 database needs a reviewed data-preserving conversion; do not stamp it."
            )
    with op.batch_alter_table("image_gallery_entries") as batch:
        batch.add_column(sa.Column("sku", sa.String(160), nullable=True))
        batch.add_column(sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"))
        batch.create_check_constraint(
            "ck_image_gallery_entries_sku",
            "sku IS NULL OR (length(sku) BETWEEN 1 AND 160 AND sku = trim(sku))",
        )
        batch.create_check_constraint("ck_image_gallery_entries_row_version", "row_version > 0")
        batch.create_index("ix_image_gallery_entries_sku", ["sku"])


def downgrade() -> None:
    with op.batch_alter_table("image_gallery_entries") as batch:
        batch.drop_index("ix_image_gallery_entries_sku")
        batch.drop_constraint("ck_image_gallery_entries_row_version", type_="check")
        batch.drop_constraint("ck_image_gallery_entries_sku", type_="check")
        batch.drop_column("row_version")
        batch.drop_column("sku")
