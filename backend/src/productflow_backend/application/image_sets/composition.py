"""Editable local drafts preserve the accepted base, language and previous composite."""

from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.composition.resources import read_base, read_font
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import require_execution_enabled
from productflow_backend.application.image_sets.drafts import lock_image_set
from productflow_backend.application.image_sets.generation import activate_generation, get_generation
from productflow_backend.application.image_sets.generation_queries import get_composite
from productflow_backend.application.image_sets.rendering import COPY_LANGUAGES, create_overlay_layers, image_set_owner
from productflow_backend.domain.composition import CompositionError
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.domain.image_set_layouts import OverlayLayout
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_version
from productflow_backend.infrastructure.db.composition_models import (
    CompositeVersion,
    CompositionDraft,
    CompositionTemplateVersion,
    FontVersion,
    LayoutVersion,
    TextLayerVersion,
)
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
)
from productflow_backend.infrastructure.db.execution_repository import has_blocking_item_operation
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGenerationItem
from productflow_backend.infrastructure.poster.overlay import compose_overlay, preflight_overlay


def require_local_edit(session: Session, root_id: str, generation_id: str) -> None:
    root = lock_image_set(session, root_id)
    generation = get_generation(session, root_id, generation_id)
    if root.archived_at or generation.cancel_requested_at:
        raise ExecutionConflict("已归档套图或已取消轮次仅保留历史预览和下载；继续制作请恢复并开始新轮")


def get_draft(session: Session, root_id: str, draft_id: str) -> CompositionDraft:
    draft = session.get(CompositionDraft, draft_id)
    if draft is None or draft.image_set_id != root_id:
        raise NotFoundError("套图排版草稿不存在")
    return draft


def lock_draft(session: Session, root_id: str, draft_id: str) -> CompositionDraft:
    draft = get_draft(session, root_id, draft_id)
    require_local_edit(session, root_id, draft.image_set_generation_id)
    session.refresh(draft)  # The pre-lock read may have waited behind another editor.
    return draft


def create_draft(session: Session, root_id: str, composite_id: str) -> CompositionDraft:
    parent = get_composite(session, root_id, composite_id)
    if parent.render_mode == "native":
        raise ExecutionConflict("此版本是完整成图，修改文字或画面请使用修改图文并确认新的图片请求")
    require_local_edit(session, root_id, parent.image_set_generation_id)
    text = session.get(TextLayerVersion, parent.text_layer_version_id)
    layout = session.get(LayoutVersion, parent.layout_version_id)
    draft = CompositionDraft(
        **image_set_owner(parent), base_artifact_id=parent.base_artifact_id, parent_composite_id=parent.id,
        copy_json={"text": text.source_copy_json["content"]["text"]}, content_language=text.content_language,
        template_version_id=layout.template_version_id, params_json=layout.resolved_params_json,
    )
    session.add(draft)
    session.flush()
    return draft


def update_draft(session: Session, root_id: str, draft_id: str, version: int, copy: str, layout: OverlayLayout):
    draft = lock_draft(session, root_id, draft_id)
    require_version(draft.row_version, version)
    if draft.accepted_operation_id:
        raise ExecutionConflict("此排版草稿已经确认，请从成品创建新的编辑稿")
    draft.copy_json, draft.params_json = {"text": copy}, layout.model_dump()
    draft.preflight_input_sha256, draft.preflight_result_json = None, None
    draft.row_version += 1
    session.flush()
    return draft


def draft_response(draft: CompositionDraft) -> dict:
    return {
        "id": draft.id, "image_set_id": draft.image_set_id, "generation_id": draft.image_set_generation_id,
        "generation_item_id": draft.image_set_generation_item_id, "source_composite_id": draft.parent_composite_id,
        "row_version": draft.row_version, "copy": draft.copy_json["text"], "layout": draft.params_json,
        "language": next(key for key, value in COPY_LANGUAGES.items() if value == draft.content_language),
        "input_sha256": draft.preflight_input_sha256, "preflight": draft.preflight_result_json,
        "accepted_operation_id": draft.accepted_operation_id,
    }


def draft_snapshot(session: Session, draft: CompositionDraft) -> dict:
    parent = session.get(CompositeVersion, draft.parent_composite_id)
    layout = session.get(LayoutVersion, parent.layout_version_id)
    template = session.get(CompositionTemplateVersion, draft.template_version_id)
    font = session.get(FontVersion, template.font_version_id)
    base = session.get(ExecutionArtifact, draft.base_artifact_id)
    if base.availability != "available":
        raise CompositionError("base_unavailable")
    return {
        "schema_version": 1, "parent_composite_id": parent.id,
        "parent_text_layer_id": parent.text_layer_version_id, "parent_layout_id": parent.layout_version_id,
        "base": {"id": base.id, "sha256": base.sha256, "storage_path": base.storage_path,
                 "attempt_id": base.attempt_id},
        "template": {"id": template.id, "sha256": template.sha256},
        "font": {"id": font.id, "sha256": font.sha256, "storage_path": font.storage_path,
                 "byte_size": font.byte_size, "face_index": font.face_index},
        "renderer": layout.renderer_config_json, "output_spec": layout.output_spec_json,
        "parameters": draft.params_json, "copy": draft.copy_json["text"], "content_language": draft.content_language,
    }


def prepare_draft(session: Session, root_id: str, draft_id: str, version: int) -> dict:
    draft = get_draft(session, root_id, draft_id)
    require_version(draft.row_version, version)
    snapshot = draft_snapshot(session, draft)
    session.rollback()
    result = {"input_sha256": canonical_hash(snapshot), "snapshot": snapshot, "ready": True, "diagnostics": []}
    try:
        read_base(snapshot)
        result["layout_report"] = preflight_overlay(snapshot, read_font(snapshot))
    except CompositionError as exc:
        result.update(ready=False, diagnostics=[exc.diagnostic.as_dict()])
    return result


def store_preflight(session: Session, root_id: str, draft_id: str, version: int, prepared: dict) -> CompositionDraft:
    draft = lock_draft(session, root_id, draft_id)
    require_version(draft.row_version, version)
    if draft.accepted_operation_id or canonical_hash(draft_snapshot(session, draft)) != prepared["input_sha256"]:
        raise ExecutionConflict("排版草稿已变化，请保存后重新预览")
    draft.preflight_input_sha256 = prepared["input_sha256"]
    draft.preflight_result_json = {key: value for key, value in prepared.items() if key != "snapshot"}
    session.flush()
    return draft


def preview_draft(
    session: Session, root_id: str, draft_id: str, version: int, copy: str, layout: OverlayLayout,
) -> bytes:
    draft = lock_draft(session, root_id, draft_id)
    require_version(draft.row_version, version)
    snapshot = {**draft_snapshot(session, draft), "copy": copy, "parameters": layout.model_dump()}
    session.rollback()
    output, _ = compose_overlay(snapshot, read_base(snapshot), read_font(snapshot))
    return output


def confirm_draft(
    session: Session, root_id: str, draft_id: str, version: int, digest: str, language: str, actor: str, prepared: dict,
) -> ExecutionOperation:
    require_execution_enabled()
    draft = lock_draft(session, root_id, draft_id)
    require_version(draft.row_version, version)
    snapshot = draft_snapshot(session, draft)
    if (draft.accepted_operation_id or not prepared["ready"] or not draft.preflight_result_json
            or not draft.preflight_result_json["ready"] or COPY_LANGUAGES[language] != draft.content_language
            or not digest == draft.preflight_input_sha256 == prepared["input_sha256"] == canonical_hash(snapshot)):
        raise ExecutionConflict("请先保存并通过排版预检，再确认当前语言和文案")
    parent = session.get(CompositeVersion, draft.parent_composite_id)
    # Anchor to the chosen composite's operation, including its retry ancestry, not only the original base.
    source_attempt = session.get(ExecutionAttempt, parent.execution_attempt_id)
    source_operation = session.get(ExecutionOperation, source_attempt.operation_id)
    if source_attempt.terminal_at is None or source_operation.state != "succeeded":
        raise ExecutionConflict("所选成品来源尚未结束，请先处理当前操作")
    if has_blocking_item_operation(session, source_operation):
        raise ExecutionConflict("此图片位置仍有未处理操作，请先核对")
    activate_generation(session, get_generation(session, root_id, draft.image_set_generation_id))
    text_id, layout_id = create_overlay_layers(session, source_operation, snapshot, actor)
    snapshot.update(text_layer_version_id=text_id, layout_version_id=layout_id)
    operation, _ = accept_operation(
        session, kind="local_composition", purpose="revision", source_kind="image_set", **image_set_owner(draft),
        snapshot={"composition": snapshot, "provider": source_operation.input_snapshot_json.get("provider", {})},
        authorization={**source_operation.authorization_snapshot_json, "actor_label": actor},
        retry_of=source_attempt, parent_operation_id=source_operation.id, stage_kinds=[("compose", "local_compose")],
    )
    position = session.get(ImageSetGenerationItem, draft.image_set_generation_item_id)
    position.latest_operation_id = operation.id
    draft.accepted_operation_id = operation.id
    draft.row_version += 1
    session.flush()
    return operation
