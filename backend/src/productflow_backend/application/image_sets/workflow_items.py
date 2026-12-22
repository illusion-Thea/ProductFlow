"""Allocate stable business slots before a generation round exists."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import lock_image_set
from productflow_backend.domain.image_sets import IMAGE_KINDS
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetItem


def ensure_workflow_items(session: Session, root_id: str, positions: Sequence[tuple[str, int]]) -> list[ImageSetItem]:
    """Caller owns transaction. Root lock serializes allocation, including legacy generation."""
    if (
        len(positions) > 10
        or len(set(positions)) != len(positions)
        or any(
            kind not in IMAGE_KINDS or type(number) is not int or not 1 <= number <= 10 for kind, number in positions
        )
    ):
        raise ExecutionConflict("图片槽位配置无效")
    root = lock_image_set(session, root_id)
    if root.archived_at is not None:
        raise ExecutionConflict("套图已归档，请先恢复后再修改")
    existing = {
        (item.kind, item.number): item
        for item in session.scalars(
            select(ImageSetItem).where(ImageSetItem.image_set_id == root_id),
        )
    }
    for kind, number in positions:
        if (kind, number) not in existing:
            item = ImageSetItem(image_set_id=root_id, kind=kind, number=number)
            session.add(item)
            existing[kind, number] = item
    session.flush()
    return [existing[position] for position in positions]
