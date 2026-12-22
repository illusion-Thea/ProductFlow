"""Persist changed-prompt revisions; confirmation accepts exactly one image request."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.composition.resources import read_font
from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import (
    has_uncertain_request,
    require_execution_enabled,
    validate_real_budget,
)
from productflow_backend.application.image_sets.drafts import get_image_set, lock_image_set
from productflow_backend.application.image_sets.generation import (
    activate_generation,
    get_generation,
    require_round_available,
)
from productflow_backend.application.image_sets.generation_queries import composite_response, get_composite
from productflow_backend.application.image_sets.revision_sources import (
    REVISION_INSTRUCTIONS,
    inherited_inputs,
    selected_evidence,
)
from productflow_backend.application.image_sets.workflow_contexts import require_workflow_enabled
from productflow_backend.config import get_settings
from productflow_backend.domain.composition import CompositionError
from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.domain.image_set_native import native_prompt
from productflow_backend.domain.image_set_reference_generation import reference_edit_prompt
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_version
from productflow_backend.infrastructure.db.base import new_id
from productflow_backend.infrastructure.db.execution_models import ExecutionAttempt, ExecutionOperation
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration, ImageSetGenerationItem
from productflow_backend.infrastructure.db.image_set_models import ImageSetAsset
from productflow_backend.infrastructure.db.image_set_result_models import ImageSetImageRevisionDraft
from productflow_backend.infrastructure.image.image_set_provider import (
    read_generation_references,
    snapshot_image_set_provider,
)
from productflow_backend.infrastructure.poster.overlay import preflight_overlay


def get_draft(session: Session, root_id: str, draft_id: str) -> ImageSetImageRevisionDraft:
    draft = session.get(ImageSetImageRevisionDraft, draft_id)
    if draft is None or draft.image_set_id != root_id:
        raise NotFoundError("画面修订草稿不存在")
    return draft


def require_root_available(session: Session, root_id: str, *, locked: bool = False) -> None:
    root = lock_image_set(session, root_id) if locked else get_image_set(session, root_id)
    if root.archived_at:
        raise ExecutionConflict("套图已归档，请先恢复后再修改画面")


def create_draft(session: Session, root_id: str, composite_id: str) -> ImageSetImageRevisionDraft:
    require_root_available(session, root_id, locked=True)
    parent = get_composite(session, root_id, composite_id)
    generation = get_generation(session, root_id, parent.image_set_generation_id)
    reference = generation.workflow_mode == "reference_guided"
    if reference:
        existing = session.scalar(select(ImageSetImageRevisionDraft).where(
            ImageSetImageRevisionDraft.image_set_id == root_id,
            ImageSetImageRevisionDraft.source_composite_id == parent.id,
            ImageSetImageRevisionDraft.context_id == generation.context_id,
            ImageSetImageRevisionDraft.accepted_operation_id.is_(None),
        ).order_by(ImageSetImageRevisionDraft.created_at.desc(), ImageSetImageRevisionDraft.id.desc()).limit(1))
        if existing:
            return existing
    inputs = inherited_inputs(session, parent)
    maximum = snapshot_image_set_provider(session)["limits"]["image_input_max_count"]
    pool = inputs["evidence_pool"]
    # Over-capacity drafts open with only the mandatory original checked. Confirmation is always explicit.
    selected = pool if not reference and len(pool) + 1 <= maximum else pool[:1]
    draft = ImageSetImageRevisionDraft(
        image_set_id=root_id, source_composite_id=parent.id, prompt=inputs["user_prompt"],
        copy_override=inputs.get("copy"),
        context_id=generation.context_id if reference else None,
        image_set_item_id=parent.image_set_item_id if reference else None,
        selected_asset_ids_json=[asset["id"] for asset in selected],
    )
    session.add(draft)
    session.flush()
    return draft


def lock_draft(session: Session, root_id: str, draft_id: str, version: int) -> ImageSetImageRevisionDraft:
    require_root_available(session, root_id, locked=True)
    draft = get_draft(session, root_id, draft_id)
    session.refresh(draft)
    require_version(draft.row_version, version)
    if draft.accepted_operation_id:
        raise ExecutionConflict("此画面修订已受理，请核验对应任务或从成品创建新稿")
    return draft


def update_draft(session: Session, root_id: str, draft_id: str, version: int,
                 prompt: str, asset_ids: list[str], copy: str | None = None,
                 natural_language_feedback: str | None = None) -> ImageSetImageRevisionDraft:
    draft = lock_draft(session, root_id, draft_id, version)
    inherited = inherited_inputs(session, get_composite(session, root_id, draft.source_composite_id))
    chosen = selected_evidence(inherited["evidence_pool"], asset_ids)
    selected_ids = [asset["id"] for asset in chosen]
    if (draft.context_id and draft.prompt == prompt and draft.selected_asset_ids_json == selected_ids
            and (copy is None or copy == draft.copy_override)
            and (natural_language_feedback is None or natural_language_feedback == draft.natural_language_feedback)):
        return draft
    if copy is not None:
        if inherited.get("render_mode") != "native":
            raise BusinessValidationError("旧版分层图片请使用本地编辑文案，不在画面修订中改字")
        draft.copy_override = copy
    draft.prompt, draft.selected_asset_ids_json = prompt, selected_ids
    if natural_language_feedback is not None:
        draft.natural_language_feedback = natural_language_feedback
    draft.selected_prompt_version_id = None
    draft.preflight_input_sha256, draft.preflight_result_json = None, None
    draft.preflight_input_summary_json = None
    draft.row_version += 1
    session.flush()
    return draft


def draft_response(session: Session, draft: ImageSetImageRevisionDraft) -> dict:
    parent = get_composite(session, draft.image_set_id, draft.source_composite_id)
    inherited = inherited_inputs(session, parent)
    generation = get_generation(session, draft.image_set_id, parent.image_set_generation_id)
    provider = snapshot_image_set_provider(session)
    assets = []
    for index, asset in enumerate(inherited["evidence_pool"]):
        row = session.get(ImageSetAsset, asset["id"])
        assets.append({"id": row.id, "name": row.filename, "primary": index == 0,
                       "preview_url": f"/api/image-sets/{draft.image_set_id}/assets/{row.id}/preview",
                       "width": asset["width"], "height": asset["height"]})
    return {
        "id": draft.id, "image_set_id": draft.image_set_id, "source_composite": composite_response(session, parent),
        "source_base_url": f"/api/image-sets/{draft.image_set_id}/composites/{parent.id}/base",
        "row_version": draft.row_version, "prompt": draft.prompt, "assets": assets,
        "context_id": draft.context_id, "item_id": draft.image_set_item_id,
        "natural_language_feedback": draft.natural_language_feedback,
        "selected_prompt_version_id": draft.selected_prompt_version_id,
        "copy": draft.copy_override,
        "selected_asset_ids": draft.selected_asset_ids_json,
        "input_max_count": provider["limits"]["image_input_max_count"],
        "model": provider["model"], "is_mock": provider["transport_kind"] == "stub",
        "creates_new_round": generation.cancel_requested_at is not None,
        "has_uncertain_request": has_uncertain_request(session, draft.image_set_id) or bool(session.scalar(
            select(ExecutionOperation.id).where(ExecutionOperation.image_set_item_id == parent.image_set_item_id,
                                                ExecutionOperation.kind.in_(["image", "local_composition"]),
                                                ExecutionOperation.state == "unknown").limit(1))),
        "input_sha256": draft.preflight_input_sha256, "preflight": draft.preflight_result_json,
        "accepted_operation_id": draft.accepted_operation_id,
    }


def draft_snapshot(session: Session, draft: ImageSetImageRevisionDraft) -> dict:
    parent = get_composite(session, draft.image_set_id, draft.source_composite_id)
    inherited = inherited_inputs(session, parent)
    position = session.get(ImageSetGenerationItem, parent.image_set_generation_item_id)
    generation = get_generation(session, draft.image_set_id, parent.image_set_generation_id)
    provider = snapshot_image_set_provider(session)
    assets = selected_evidence(inherited["evidence_pool"], draft.selected_asset_ids_json)
    native = inherited.get("render_mode") == "native"
    spec = inherited["output_spec"] if native else inherited["composition"]["output_spec"]
    width, height = (spec[key] for key in ("width", "height"))
    snapshot = {
        **inherited, "schema_version": 2, "source_kind": "image_set", "image_set_id": draft.image_set_id,
        "source_generation_id": generation.id, "source_generation_item_id": position.id,
        "creates_new_round": generation.cancel_requested_at is not None, "plan_version_id": generation.plan_version_id,
        "kind": position.snapshot_json["kind"], "number": position.snapshot_json["number"],
        "purpose": position.snapshot_json["purpose"], "width": width, "height": height, "size": f"{width}x{height}",
        "provider": provider, "assets": assets, "selected_asset_ids": [asset["id"] for asset in assets],
        "user_prompt": draft.prompt,
    }
    if generation.workflow_mode == "reference_guided":
        snapshot.update(workflow_mode="reference_guided", context_id=generation.context_id,
                        confirmed_prompt_version_id=position.confirmed_prompt_version_id,
                        revision_draft_id=draft.id, revision_row_version=draft.row_version,
                        revision_prompt_version_id=draft.selected_prompt_version_id,
                        natural_language_feedback=draft.natural_language_feedback)
    if native:
        snapshot["copy"] = draft.copy_override if draft.copy_override is not None else inherited["copy"]
        if generation.workflow_mode == "reference_guided":
            snapshot["reference_compiler_version"] = "reference_edit_v1"
            snapshot["base_prompt"] = reference_edit_prompt(
                copy=snapshot["copy"], prompt=draft.prompt, language=snapshot["language"],
            )
        elif snapshot["kind"] == "white" and snapshot["copy"].strip():
            raise BusinessValidationError("白底图不添加文案，请清空文案后确认")
        else:
            snapshot["base_prompt"] = native_prompt(
                kind=snapshot["kind"], language=snapshot["language"], copy=snapshot["copy"],
                prompt=draft.prompt, style_brief=inherited["style_brief"], revision=True,
                version=inherited.get("native_prompt_version", 1),
            )
    else:
        snapshot["base_prompt"] = (REVISION_INSTRUCTIONS + draft.prompt + "\n可读留白："
                                   + inherited["composition"]["parameters"].get("negative_space", ""))
    return snapshot


def prepare_draft(session: Session, root_id: str, draft_id: str, version: int) -> dict:
    require_root_available(session, root_id)
    draft = get_draft(session, root_id, draft_id)
    require_version(draft.row_version, version)
    snapshot = draft_snapshot(session, draft)
    session.rollback()
    provider = snapshot["provider"]
    if not snapshot["user_prompt"].strip():
        raise BusinessValidationError("请填写本次画面调整提示词")
    if len(snapshot["base_prompt"]) > provider["prompt_max_length"]:
        raise BusinessValidationError("完整画面提示词超出模型限制，请缩短后重新预检")
    if provider["allowed_sizes"] and snapshot["size"] not in provider["allowed_sizes"]:
        raise BusinessValidationError("当前图片模型不支持所选版本尺寸，请更换支持该尺寸的模型配置")
    images = read_generation_references(snapshot)
    result = {"snapshot": snapshot, "input_sha256": canonical_hash(snapshot), "ready": True, "diagnostics": [],
              "model": provider["model"], "is_mock": provider["transport_kind"] == "stub",
              "input_count": len(snapshot["assets"]) + 1, "request_count": 1}
    if draft.context_id:
        result["input_summary"] = {
            "compiled_prompt": snapshot["base_prompt"], "source_composite_id": draft.source_composite_id,
            "image_count": len(images), "image_total_bytes": sum(len(image.bytes_data) for image in images),
            "width": snapshot["width"], "height": snapshot["height"],
            "selected_asset_ids": snapshot["selected_asset_ids"], "compiler_version": "reference_edit_v1",
        }
    if snapshot.get("render_mode") == "native":
        return result
    try:
        result["layout_report"] = preflight_overlay(snapshot["composition"], read_font(snapshot["composition"]))
    except CompositionError as exc:
        result.update(ready=False, diagnostics=[exc.diagnostic.as_dict()])
    return result


def store_preflight(session: Session, root_id: str, draft_id: str, version: int, prepared: dict):
    draft = lock_draft(session, root_id, draft_id, version)
    if canonical_hash(draft_snapshot(session, draft)) != prepared["input_sha256"]:
        raise ExecutionConflict("草稿、来源轮次或模型配置已变化，请重新预检")
    draft.preflight_input_sha256 = prepared["input_sha256"]
    draft.preflight_result_json = {key: value for key, value in prepared.items() if key != "snapshot"}
    draft.preflight_input_summary_json = prepared.get("input_summary")
    session.flush()
    return draft


def require_admission(session: Session, parent, source_generation) -> list[str]:
    if source_generation.cancel_requested_at:
        require_round_available(session, parent.image_set_id)
    elif session.scalar(select(ImageSetGeneration.id).where(
        ImageSetGeneration.image_set_id == parent.image_set_id, ImageSetGeneration.state == "active",
        ImageSetGeneration.id != source_generation.id,
    )):
        raise ExecutionConflict("另一轮仍在执行，请等待结束后再继续此轮")
    unresolved = list(session.scalars(select(ExecutionOperation).where(
        ExecutionOperation.image_set_item_id == parent.image_set_item_id,
        ExecutionOperation.kind.in_(["image", "local_composition"]),
        ExecutionOperation.state.in_(["queued", "running", "unknown", "awaiting_local_decision", "dispatch_blocked"]),
    )))
    if any(row.state != "unknown" or row.wait_closed_at is None for row in unresolved):
        raise ExecutionConflict("此图片位置仍有未处理操作，请先结束或明确关闭等待")
    return [row.id for row in unresolved]


def confirm_draft(session: Session, root_id: str, draft_id: str, version: int,
                  digest: str, actor: str, prepared: dict, acknowledge: bool) -> ExecutionOperation:
    require_execution_enabled()
    draft = lock_draft(session, root_id, draft_id, version)
    snapshot = draft_snapshot(session, draft)
    if (not prepared["ready"] or not draft.preflight_result_json or not draft.preflight_result_json["ready"]
            or not digest == draft.preflight_input_sha256 == prepared["input_sha256"] == canonical_hash(snapshot)):
        raise ExecutionConflict("草稿、来源或模型配置已变化，请重新预检并确认")
    parent = get_composite(session, root_id, draft.source_composite_id)
    generation = get_generation(session, root_id, parent.image_set_generation_id)
    if generation.workflow_mode == "reference_guided":
        require_workflow_enabled()
    source_attempt = session.get(ExecutionAttempt, parent.execution_attempt_id)
    source_operation = session.get(ExecutionOperation, source_attempt.operation_id)
    cancelled_source = generation.cancel_requested_at is not None and source_operation.state == "cancelled"
    if not cancelled_source and (source_attempt.terminal_at is None or source_operation.state != "succeeded"):
        raise ExecutionConflict("所选成品来源操作尚未结束，请先处理当前操作")
    unknown_ids = require_admission(session, parent, generation)
    if (unknown_ids or has_uncertain_request(session, root_id)) and not acknowledge:
        raise ExecutionConflict("此前请求的结果或计费未知，请明确确认可能重复计费后再重做")
    validate_real_budget(session, snapshot["provider"])
    source_position = session.get(ImageSetGenerationItem, parent.image_set_generation_item_id)
    if generation.cancel_requested_at:
        generation = ImageSetGeneration(
            id=new_id(), image_set_id=root_id, kind="single_revision", source_composite_id=parent.id,
            plan_version_id=generation.plan_version_id, language=snapshot["language"],
            workflow_mode=generation.workflow_mode, context_id=generation.context_id,
            snapshot_json=snapshot, input_hash=canonical_hash(snapshot), accepted_by_label=actor,
        )
        session.add(generation)
        session.flush()
        position = ImageSetGenerationItem(
            id=new_id(), image_set_id=root_id, generation_id=generation.id, item_id=parent.image_set_item_id,
            context_id=generation.context_id, language=generation.language if generation.context_id else None,
            confirmed_prompt_version_id=source_position.confirmed_prompt_version_id,
            snapshot_json=snapshot, input_hash=canonical_hash(snapshot),
        )
        session.add(position)
        session.flush()
    else:
        # The existing dispatcher is bound to its release. Never relabel an old round into a different release.
        if source_operation.release_id != get_settings().execution_release_id:
            raise ExecutionConflict("此轮属于另一执行版本，请在对应环境中继续制作")
        position = session.get(ImageSetGenerationItem, parent.image_set_generation_item_id)
        activate_generation(session, generation)
    operation, _ = accept_operation(
        session, kind="image", purpose="revision", source_kind="image_set", image_set_id=root_id,
        image_set_item_id=parent.image_set_item_id, image_set_generation_id=generation.id,
        image_set_generation_item_id=position.id, snapshot=snapshot, retry_of=source_attempt,
        parent_operation_id=source_operation.id, authorization={
            "actor_kind": "shared_admin", "actor_label": actor, "access": "shared_verified_login",
            "acknowledge_possible_duplicate_charge": acknowledge, "image_set_acknowledged_unknowns": unknown_ids,
        },
    )
    draft.accepted_operation_id, draft.row_version = operation.id, draft.row_version + 1
    session.flush([draft])
    position.latest_operation_id = operation.id
    session.flush()
    return operation
