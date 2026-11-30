from typing import Any

from sqlalchemy import JSON, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from productflow_backend.infrastructure.db.base import Base, Record


class MaskAsset(Base, Record):
    """Immutable normalized inputs, source lineage and confirmation snapshot."""

    __tablename__ = "mask_assets"
    task_id: Mapped[str] = mapped_column(ForeignKey("production_tasks.id", ondelete="RESTRICT"), index=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("production_items.id", ondelete="RESTRICT"))
    base_artifact_id: Mapped[str] = mapped_column(ForeignKey("execution_artifacts.id", ondelete="RESTRICT"))
    parent_composite_id: Mapped[str] = mapped_column(ForeignKey("composite_versions.id", ondelete="RESTRICT"))
    input_sha256: Mapped[str] = mapped_column(String(64))
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSON)
