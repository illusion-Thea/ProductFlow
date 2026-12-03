"""Feedback never performs work; a per-round current composite is an explicit choice."""

from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.drafts import lock_image_set
from productflow_backend.application.image_sets.generation import get_generation
from productflow_backend.application.image_sets.generation_queries import get_composite
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.model_execution import ExecutionConflict, require_version
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGenerationItem
from productflow_backend.infrastructure.db.image_set_result_models import (
    ImageSetFeedbackEvent,
    ImageSetFeedbackState,
    ImageSetSelectionEvent,
    ImageSetSelectionState,
)


def get_position(session: Session, root_id: str, generation_id: str, position_id: str) -> ImageSetGenerationItem:
    position = session.get(ImageSetGenerationItem, position_id)
    if position is None or position.image_set_id != root_id or position.generation_id != generation_id:
        raise NotFoundError("套图轮次中的图片位置不存在")
    return position


def _record_selection(
    session: Session, position_id: str, previous: ImageSetSelectionState | None,
    composite_id: str | None, actor: str, reason: str | None,
) -> ImageSetSelectionState:
    event = ImageSetSelectionEvent(
        generation_item_id=position_id, revision=(previous.row_version if previous else 0) + 1,
        previous_composite_id=previous.composite_id if previous else None, composite_id=composite_id,
        actor_label=actor, reason=reason, created_at=utcnow(),
    )
    session.add(event)
    session.flush()
    state = previous or ImageSetSelectionState(generation_item_id=position_id)
    state.composite_id, state.row_version = composite_id, event.revision
    state.last_event_id, state.actor_label, state.updated_at = event.id, actor, event.created_at
    session.add(state)
    session.flush()
    return state


def set_feedback(
    session: Session, root_id: str, composite_id: str, version: int, feedback: str, actor: str, reason: str | None,
) -> None:
    lock_image_set(session, root_id)
    composite = get_composite(session, root_id, composite_id)
    state = session.get(ImageSetFeedbackState, composite_id, populate_existing=True)
    require_version(state.row_version if state else 0, version)
    previous = state.feedback if state else "undecided"
    if feedback == previous:
        return
    selected = session.get(ImageSetSelectionState, composite.image_set_generation_item_id, populate_existing=True)
    if feedback != "adopted" and selected and selected.composite_id == composite_id:
        # Clear first so the database never accepts a selected, non-adopted composite.
        _record_selection(session, selected.generation_item_id, selected, None, actor, "撤销采用时清除当前成品")
    event = ImageSetFeedbackEvent(
        composite_id=composite_id, revision=version + 1, previous_feedback=previous, feedback=feedback,
        actor_label=actor, reason=reason, created_at=utcnow(),
    )
    session.add(event)
    session.flush()
    state = state or ImageSetFeedbackState(composite_id=composite_id)
    state.feedback, state.row_version, state.last_event_id = feedback, event.revision, event.id
    state.actor_label, state.updated_at = actor, event.created_at
    session.add(state)
    get_generation(session, root_id, composite.image_set_generation_id).status_version += 1
    session.flush()


def set_selection(
    session: Session, root_id: str, generation_id: str, position_id: str, version: int,
    composite_id: str | None, actor: str, reason: str | None,
) -> None:
    lock_image_set(session, root_id)
    get_position(session, root_id, generation_id, position_id)
    state = session.get(ImageSetSelectionState, position_id, populate_existing=True)
    require_version(state.row_version if state else 0, version)
    if composite_id is not None:
        composite = get_composite(session, root_id, composite_id)
        feedback = session.get(ImageSetFeedbackState, composite_id, populate_existing=True)
        if composite.image_set_generation_item_id != position_id:
            raise ExecutionConflict("当前成品只能选本轮此位置的版本，请先切换到对应轮次")
        if feedback is None or feedback.feedback != "adopted":
            raise ExecutionConflict("请先将此版本标记为采用，再选为当前成品")
    if (state.composite_id if state else None) == composite_id:
        return
    _record_selection(session, position_id, state, composite_id, actor, reason)
    get_generation(session, root_id, generation_id).status_version += 1
    session.flush()
