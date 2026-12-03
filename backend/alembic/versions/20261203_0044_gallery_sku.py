"""Add optional gallery SKU classification without changing source assets."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261203_0044"
down_revision = "20261203_0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
