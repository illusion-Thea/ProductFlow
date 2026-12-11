"""Explicit revision candidate selection; immutable results never overwrite a live draft."""

from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets import image_revisions
from productflow_backend.application.image_sets.analysis import is_cancelled
from productflow_backend.application.image_sets.workflow_contexts import require_workflow_enabled
from productflow_backend.application.image_sets.workflow_inputs import source_matches
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetSlotPromptVersion


def applicable(session: Session, version: ImageSetSlotPromptVersion) -> bool:
    if version.source != "prompt_rewrite" or not version.revision_draft_id:
        return False
    operation = session.get(ExecutionOperation, version.operation_id)
    return bool(operation and operation.state == "succeeded" and not is_cancelled(session, operation)
                and source_matches(session, operation.input_snapshot_json))


def select_candidate(session: Session, root_id: str, draft_id: str, version: int, candidate_id: str):
    require_workflow_enabled()
    draft = image_revisions.lock_draft(session, root_id, draft_id, version)
    candidate = session.get(ImageSetSlotPromptVersion, candidate_id)
    if not candidate or (
        candidate.image_set_id, candidate.context_id, candidate.item_id, candidate.revision_draft_id,
    ) != (
        root_id, draft.context_id, draft.image_set_item_id, draft.id,
    ):
        raise NotFoundError("本次改稿的提示词候选不存在")
    if not applicable(session, candidate):
        raise ExecutionConflict("改稿输入已变化，此候选仅供历史查看；不会覆盖当前草稿")
    draft.prompt, draft.copy_override = candidate.visual_prompt, candidate.copy_text
    draft.selected_prompt_version_id = candidate.id
    draft.preflight_input_sha256 = draft.preflight_result_json = draft.preflight_input_summary_json = None
    draft.row_version += 1
    session.flush()
    return draft
