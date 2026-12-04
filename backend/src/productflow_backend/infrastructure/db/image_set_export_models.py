from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.base import Base, Record


class ImageSetExportVariant(Base, Record):
    __tablename__ = "image_set_export_variants"
    __table_args__ = (
        UniqueConstraint("composite_id", "spec_id", "transform_version", name="uq_image_set_export_transform"),
        CheckConstraint(
            "spec_id IN (800, 1200) AND width = spec_id AND height = spec_id", name="ck_image_set_export_size"
        ),
        CheckConstraint("byte_size > 0 AND byte_size <= 26214400", name="ck_image_set_export_bytes"),
    )
    image_set_id: Mapped[str] = mapped_column(ForeignKey("image_sets.id", ondelete="RESTRICT"), index=True)
    composite_id: Mapped[str] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"), index=True)
    source_artifact_id: Mapped[str] = mapped_column(ForeignKey("execution_artifacts.id", ondelete="RESTRICT"))
    source_sha256: Mapped[str] = mapped_column(String(64))
    spec_id: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    transform_version: Mapped[str] = mapped_column(String(64))
    storage_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    byte_size: Mapped[int] = mapped_column(Integer)
