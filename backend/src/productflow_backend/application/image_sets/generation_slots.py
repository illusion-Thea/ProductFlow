"""Save and confirm unaccepted positions without changing a round's frozen evidence."""

from __future__ import annotations

import hashlib
from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import require_execution_enabled, validate_real_budget
from productflow_backend.application.image_sets.drafts import lock_image_set, require_editable
from productflow_backend.application.image_sets.generation import activate_generation, get_generation, slot_base_prompt
from productflow_backend.application.image_sets.generation_admission import acknowledged_unknowns
from productflow_backend.config import get_settings
from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.domain.image_set_native import native_prompt
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_version
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration, ImageSetGenerationItem
from productflow_backend.infrastructure.image.image_set_provider import (
    read_generation_images,
    snapshot_image_set_provider,
)
from productflow_backend.infrastructure.poster.overlay import preflight_overlay
from productflow_backend.infrastructure.storage import LocalStorage


def editable_slot(session: Session, root_id: str, round_id: str, position_id: str,
                  version: int) -> tuple[ImageSetGeneration, ImageSetGenerationItem]:
    root = lock_image_set(session, root_id)
    require_editable(root, root.row_version)
    generation = get_generation(session, root_id, round_id)
    if generation.workflow_mode == "reference_guided":
        raise ExecutionConflict("请在单图目标工作流中确认准确方案，再生成此图")
    position = session.get(ImageSetGenerationItem, position_id)
    if position is None or position.generation_id != round_id or position.image_set_id != root_id:
        raise NotFoundError("图片槽位不存在")
    require_version(position.row_version, version)
    if generation.confirmation_mode != "per_slot" or generation.cancel_requested_at:
        raise ExecutionConflict("此轮不接受逐图确认，或已经取消")
    if position.latest_operation_id or session.scalar(select(ExecutionOperation.id).where(
        ExecutionOperation.image_set_generation_item_id == position.id,
    ).limit(1)):
        raise ExecutionConflict("此图已经受理，请使用重做或成品编辑入口")
    if canonical_hash(position.snapshot_json) != position.input_hash:
        raise ExecutionConflict("图片槽位输入校验失败，请刷新后核对")
    return generation, position


def compiled_slot_prompt(inputs: dict) -> str:
    if inputs.get("render_mode") == "native":
        return native_prompt(kind=inputs["kind"], language=inputs["language"], copy=inputs["copy"],
                             prompt=inputs["user_prompt"], style_brief=inputs["style_brief"],
                             version=inputs.get("native_prompt_version", 1))
    return slot_base_prompt(inputs["user_prompt"], inputs["composition"]["parameters"]["negative_space"])


def save_slot(session: Session, root_id: str, round_id: str, position_id: str, version: int,
              copy: str, prompt: str) -> ImageSetGenerationItem:
    generation, position = editable_slot(session, root_id, round_id, position_id, version)
    inputs = deepcopy(position.snapshot_json)
    if inputs.get("render_mode") == "native":
        inputs["copy"] = copy
    else:
        inputs["composition"]["copy"] = copy
    inputs["user_prompt"] = prompt
    inputs["base_prompt"] = compiled_slot_prompt(inputs)
    if canonical_hash(inputs) != position.input_hash:
        position.snapshot_json, position.input_hash = inputs, canonical_hash(inputs)
        position.row_version += 1
        generation.status_version += 1
    session.flush()
    return position


def prepare_slot(session: Session, root_id: str, round_id: str, position_id: str, version: int) -> dict:
    require_execution_enabled()
    _, position = editable_slot(session, root_id, round_id, position_id, version)
    inputs = deepcopy(position.snapshot_json)
    if inputs["release_id"] != get_settings().execution_release_id:
        raise ExecutionConflict("此轮属于另一执行版本，请在对应环境中继续制作")
    if inputs["provider"] != snapshot_image_set_provider(session):
        raise ExecutionConflict("此轮的模型配置已经变化，请恢复原配置或取消后开始新轮")
    validate_real_budget(session, inputs["provider"])
    session.rollback()
    if not inputs["user_prompt"].strip():
        raise BusinessValidationError("请先填写当前图片的提示词")
    if inputs["base_prompt"] != compiled_slot_prompt(inputs):
        raise ExecutionConflict("图片提示词校验失败，请重新保存并核对")
    if len(inputs["base_prompt"]) > inputs["provider"]["prompt_max_length"]:
        raise BusinessValidationError("拼接后的底图提示词超出限制，请缩短提示词")
    allowed = inputs["provider"]["allowed_sizes"]
    if allowed and inputs["size"] not in allowed:
        raise BusinessValidationError("本图尺寸不在供应商配置的支持列表中")
    if inputs.get("render_mode") == "native":
        if inputs["kind"] == "white" and inputs["copy"].strip():
            raise BusinessValidationError("白底图不添加文案，请清空该图文案后确认")
    else:
        font = inputs["composition"]["font"]
        try:
            content = LocalStorage().resolve(font["storage_path"]).read_bytes()
        except OSError as exc:
            raise BusinessValidationError("本轮字体文件不可用，请恢复文件后重试") from exc
        if hashlib.sha256(content).hexdigest() != font["sha256"] or len(content) != font["byte_size"]:
            raise ExecutionConflict("本轮字体文件校验失败")
        preflight_overlay(inputs["composition"], content)
    read_generation_images(inputs)
    return inputs


def confirm_slot(session: Session, root_id: str, round_id: str, position_id: str, version: int,
                 prepared: dict, actor: str, acknowledge: bool) -> ImageSetGenerationItem:
    require_execution_enabled()
    generation, position = editable_slot(session, root_id, round_id, position_id, version)
    if (canonical_hash(prepared) != position.input_hash
            or prepared["release_id"] != get_settings().execution_release_id
            or prepared["provider"] != snapshot_image_set_provider(session)):
        raise ExecutionConflict("输入或模型配置已变化，请重新确认")
    unresolved = list(session.scalars(select(ExecutionOperation).where(
        ExecutionOperation.image_set_item_id == position.item_id,
        ExecutionOperation.kind.in_(["image", "local_composition"]),
        ExecutionOperation.state.in_(["queued", "running", "unknown", "awaiting_local_decision", "dispatch_blocked"]),
    )))
    if any(row.state != "unknown" or row.wait_closed_at is None for row in unresolved):
        raise ExecutionConflict("此图片位置仍有未处理操作，请先结束或明确关闭等待")
    # Another position's ordinary running request is not an unknown or a duplicate charge.
    unknown_ids = acknowledged_unknowns(session, root_id, acknowledge)
    validate_real_budget(session, prepared["provider"])
    activate_generation(session, generation)
    operation, _ = accept_operation(
        session, kind="image", purpose="initial", source_kind="image_set", image_set_id=root_id,
        image_set_item_id=position.item_id, image_set_generation_id=round_id,
        image_set_generation_item_id=position.id, snapshot=prepared,
        authorization={"actor_kind": "shared_admin", "actor_label": actor, "access": "shared_verified_login",
                       "confirmed_item_version": version, "acknowledge_possible_duplicate_charge": acknowledge,
                       "image_set_acknowledged_unknowns": unknown_ids},
    )
    position.latest_operation_id = operation.id
    session.flush()
    return position
