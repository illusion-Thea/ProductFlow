"""Retain actual original/working-copy metadata without guessing historical values."""
import sqlalchemy as sa

from alembic import op

revision = "20261202_0038"
down_revision = "20261202_0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("image_set_assets") as batch:
        batch.add_column(sa.Column("processed_byte_size", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("original_width", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("original_height", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("resized", sa.Boolean(), nullable=True))
        batch.create_check_constraint(
            "ck_image_set_asset_processing",
            "(processed_byte_size IS NULL OR processed_byte_size > 0) AND "
            "(original_width IS NULL OR original_width > 0) AND (original_height IS NULL OR original_height > 0)",
        )


def downgrade() -> None:
    raise RuntimeError("Retain image-set original/working-copy provenance; use a compatible application rollback")
