"""Preflight and accept one confirmed slot, reusing the existing durable image executor."""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.execution.submission import accept_operation
from productflow_backend.application.image_sets.analysis import require_execution_enabled, validate_real_budget
from productflow_backend.application.image_sets.drafts import get_asset
from productflow_backend.application.image_sets.generation import require_round_available
from productflow_backend.application.image_sets.generation_admission import acknowledged_unknowns, uncertain_request_ids
from productflow_backend.application.image_sets.reference_analysis import get_version, locked_draft
from productflow_backend.config import get_settings
from productflow_backend.domain.image_set_reference_generation import REFERENCE_COMPILER, reference_prompt
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration, ImageSetGenerationItem
from productflow_backend.infrastructure.image.image_set_provider import (
    read_generation_references,
    snapshot_image_set_provider,
)


def current_round(session: Session, root_id: str, context_id: str) -> ImageSetGeneration | None:
    active = session.scalar(select(ImageSetGeneration).where(
        ImageSetGeneration.image_set_id == root_id, ImageSetGeneration.state == "active",
    ))
    if active and (active.workflow_mode != "reference_guided" or active.context_id != context_id):
        raise ExecutionConflict("另一稿仍有活动轮次，请结束或取消该轮后再生成本稿")
    return active


def require_slot_available(session: Session, root_id: str, item_id: str) -> None:
    operations = session.scalars(select(ExecutionOperation).where(
        ExecutionOperation.image_set_id == root_id, ExecutionOperation.image_set_item_id == item_id,
        ExecutionOperation.kind.in_(["image", "local_composition"]),
        ExecutionOperation.state.in_(["queued", "running", "unknown", "awaiting_local_decision", "dispatch_blocked"]),
    ))
    if any(row.state != "unknown" or row.wait_closed_at is None for row in operations):
        raise ExecutionConflict("此图片位置仍有未处理操作，请先结束或明确关闭等待")


def build_inputs(session: Session, root_id: str, context_id: str, item_id: str, payload: dict) -> tuple[dict, dict]:
    require_execution_enabled()
    context, draft, reference = locked_draft(session, root_id, context_id, item_id, payload)
    version = get_version(session, draft, payload["prompt_version_id"])
    if not reference or draft.confirmed_prompt_version_id != version.id or (
        version.input_hash, version.reference_asset_id, version.copy_text, version.visual_prompt, version.language
    ) != (draft.input_hash, reference.id, draft.copy_text, draft.visual_prompt, context.language):
        raise ExecutionConflict("本图方案尚未确认或确认已失效，请先确认准确版本")
    require_slot_available(session, root_id, item_id)
    generation = current_round(session, root_id, context_id)
    if generation:
        position = session.scalar(select(ImageSetGenerationItem).where(
            ImageSetGenerationItem.generation_id == generation.id, ImageSetGenerationItem.item_id == item_id,
        ))
        if position is None or position.latest_operation_id or session.scalar(select(ExecutionOperation.id).where(
            ExecutionOperation.image_set_generation_item_id == position.id,
        ).limit(1)):
            raise ExecutionConflict("此图已经受理，请从已有结果或操作继续处理")
    elif session.scalar(select(ImageSetGeneration.id).where(
        ImageSetGeneration.context_id == context_id,
    ).limit(1)):
        # A closed round is historical; confirmation must not silently create a repeat round.
        raise ExecutionConflict("本稿轮次已结束或取消；请从历史结果继续，或保存新商品输入建立新稿")
    else:
        require_round_available(session, root_id)
    provider = snapshot_image_set_provider(session)
    validate_real_budget(session, provider)
    release = get_settings().execution_release_id
    assets = []
    for source in context.snapshot_json["product_assets"]:
        asset = get_asset(session, root_id, source["asset_id"])
        if asset.normalized_sha256 != source["sha256"]:
            raise ExecutionConflict("本稿商品依据已变化，请核对原图")
        assets.append({"id": asset.id, "normalized_path": asset.normalized_path,
                       "original_sha256": asset.original_sha256, "normalized_sha256": asset.normalized_sha256,
                       "width": asset.width, "height": asset.height})
    selected = payload["selected_asset_ids"]
    ids = [asset["id"] for asset in assets]
    if (not selected or len(selected) != len(set(selected)) or ids[0] not in selected
            or any(i not in ids for i in selected)):
        raise ExecutionConflict("必须保留本稿商品原图，只能选择本稿的补充商品依据")
    common = {"schema_version": 1, "source_kind": "image_set", "workflow_mode": "reference_guided",
              "image_set_id": root_id, "context_id": context.id, "context_input_hash": context.input_hash,
              "source_draft_revision": context.source_draft_revision, "plan_version_id": None,
              "language": context.language, "provider": provider, "assets": assets, "release_id": release,
              "render_mode": "native", "reference_compiler_version": REFERENCE_COMPILER,
              "confirmation_mode": "per_slot"}
    if generation and any(generation.snapshot_json.get(k) != v for k, v in common.items()):
        raise ExecutionConflict("本轮商品依据、模型配置或执行版本已变化，请恢复配置后继续")
    specification = next(row for row in context.snapshot_json["items"] if row["item_id"] == item_id)
    prompt = reference_prompt(copy=version.copy_text, prompt=version.visual_prompt, language=context.language)
    size = f"{specification['width']}x{specification['height']}"
    if len(prompt) > provider["prompt_max_length"]:
        raise ExecutionConflict("完整成图提示词超出模型限制，请缩短方案并重新确认")
    if provider["allowed_sizes"] and size not in provider["allowed_sizes"]:
        raise ExecutionConflict("本图尺寸不在图片模型支持列表中，请调整规格后建立新稿")
    inputs = {**common, **specification, "size": size, "purpose": f"{specification['kind']}-{specification['number']}",
              "assets": [asset for asset in assets if asset["id"] in selected],
              "slot_draft_id": draft.id, "draft_row_version": draft.row_version, "draft_input_hash": draft.input_hash,
              "confirmed_prompt_version_id": version.id, "reference_asset_id": reference.id,
              "reference_sha256": reference.sha256, "copy": version.copy_text,
              "user_prompt": version.visual_prompt, "base_prompt": prompt}
    return inputs, {**common, "entries": context.snapshot_json["items"]}


def prepare(session: Session, root_id: str, context_id: str, item_id: str, payload: dict) -> dict:
    inputs, _ = build_inputs(session, root_id, context_id, item_id, payload)
    session.rollback()  # File decoding and size verification must not hold the root lock.
    images = read_generation_references(inputs)
    prepared = {**inputs, "input_summary": {"image_count": len(images),
            "image_bytes": [len(image.bytes_data) for image in images],
            "image_total_bytes": sum(len(image.bytes_data) for image in images)}}
    if prepared["input_summary"]["image_total_bytes"] + len(json.dumps(prepared).encode()) + 64 * 1024 > (
        inputs["provider"]["limits"]["image_request_max_bytes"]
    ):
        raise ExecutionConflict("实际商品图片和最终提示词超过图片模型请求大小限制")
    return prepared


def preflight_response(session: Session, inputs: dict) -> dict:
    return {
        "set_id": inputs["image_set_id"], "context_id": inputs["context_id"], "item_id": inputs["item_id"],
        "draft_id": inputs["slot_draft_id"], "draft_row_version": inputs["draft_row_version"],
        "prompt_version_id": inputs["confirmed_prompt_version_id"], "input_sha256": canonical_hash(inputs),
        "compiled_prompt": inputs["base_prompt"], "copy": inputs["copy"], "language": inputs["language"],
        "compiler_version": inputs["reference_compiler_version"], "width": inputs["width"], "height": inputs["height"],
        "model": inputs["provider"]["model"], "is_mock": inputs["provider"]["transport_kind"] == "stub",
        "has_uncertain_request": bool(uncertain_request_ids(session, inputs["image_set_id"])),
        "image_count": inputs["input_summary"]["image_count"],
        "image_total_bytes": inputs["input_summary"]["image_total_bytes"],
        "images": [{"asset_id": a["id"], "sha256": a["normalized_sha256"], "width": a["width"],
                    "height": a["height"], "primary": i == 0,
                    "byte_size": inputs["input_summary"]["image_bytes"][i]} for i, a in enumerate(inputs["assets"])],
    }


def accept(session: Session, root_id: str, context_id: str, item_id: str, payload: dict,
           prepared: dict, actor: str) -> tuple[ImageSetGeneration, ImageSetGenerationItem]:
    inputs, round_snapshot = build_inputs(session, root_id, context_id, item_id, payload)
    digest = canonical_hash(prepared)
    if canonical_hash(inputs) != canonical_hash({k: v for k, v in prepared.items() if k != "input_summary"}) or (
        digest != payload["preflight_sha256"]
    ):
        raise ExecutionConflict("生成预检已失效，请重新核对输入后确认")
    inputs = prepared
    unknowns = acknowledged_unknowns(session, root_id, payload["acknowledge_possible_duplicate_charge"])
    generation = current_round(session, root_id, context_id)
    if generation is None:
        generation = ImageSetGeneration(image_set_id=root_id, workflow_mode="reference_guided", context_id=context_id,
                                        language=inputs["language"], confirmation_mode="per_slot", plan_version_id=None,
                                        snapshot_json=round_snapshot, input_hash=canonical_hash(round_snapshot),
                                        accepted_by_label=actor)
        session.add(generation)
        session.flush()
        for spec in round_snapshot["entries"]:
            pending = {**round_snapshot, **spec, "copy": "", "user_prompt": "", "base_prompt": "",
                       "purpose": f"{spec['kind']}-{spec['number']}"}
            session.add(ImageSetGenerationItem(image_set_id=root_id, generation_id=generation.id,
                        context_id=context_id, language=inputs["language"], item_id=spec["item_id"],
                        snapshot_json=pending, input_hash=canonical_hash(pending)))
        session.flush()
    position = session.scalar(select(ImageSetGenerationItem).where(
        ImageSetGenerationItem.generation_id == generation.id, ImageSetGenerationItem.item_id == item_id,
    ).with_for_update())
    position.snapshot_json, position.input_hash = inputs, digest
    position.confirmed_prompt_version_id = inputs["confirmed_prompt_version_id"]
    position.row_version += 1
    session.flush()  # PG validates the frozen position before the initial Operation exists.
    operation, _ = accept_operation(
        session, kind="image", purpose="initial", source_kind="image_set", image_set_id=root_id,
        image_set_item_id=item_id, image_set_generation_id=generation.id, image_set_generation_item_id=position.id,
        snapshot=inputs, authorization={"actor_kind": "shared_admin", "actor_label": actor,
            "access": "shared_verified_login", "image_set_acknowledged_unknowns": unknowns,
            "acknowledge_possible_duplicate_charge": payload["acknowledge_possible_duplicate_charge"]},
    )
    position.latest_operation_id = operation.id
    generation.status_version += 1
    session.flush()
    return generation, position
