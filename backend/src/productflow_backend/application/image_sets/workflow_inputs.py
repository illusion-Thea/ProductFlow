"""Resolve immutable per-slot sources before acceptance; file I/O happens after the read transaction."""

from __future__ import annotations

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets import image_revisions, slot_workflows
from productflow_backend.application.image_sets.analysis import require_execution_enabled, validate_real_budget
from productflow_backend.application.image_sets.drafts import get_asset, get_image_set
from productflow_backend.application.image_sets.generation import get_generation
from productflow_backend.application.image_sets.generation_queries import get_composite
from productflow_backend.application.image_sets.reference_assets import get_reference
from productflow_backend.application.image_sets.workflow_contexts import (
    get_context,
    require_current_context,
    require_unarchived,
    require_workflow_enabled,
)
from productflow_backend.domain.image_set_workflow_execution import WorkflowTextInput
from productflow_backend.domain.model_execution import ExecutionConflict, canonical_hash, require_version
from productflow_backend.infrastructure.db.execution_models import ExecutionArtifact
from productflow_backend.infrastructure.provider_config import snapshot_text_analysis_provider
from productflow_backend.infrastructure.text.image_set_analysis import read_analysis_images
from productflow_backend.infrastructure.text.image_set_workflow import rules


def revision_hash(draft) -> str:
    return canonical_hash(
        {
            key: getattr(draft, key)
            for key in (
                "id",
                "row_version",
                "source_composite_id",
                "context_id",
                "image_set_item_id",
                "natural_language_feedback",
                "prompt",
                "copy_override",
                "selected_asset_ids_json",
                "selected_prompt_version_id",
                "accepted_operation_id",
            )
        }
    )


def composite_source(session: Session, root_id: str, context_id: str, item_id: str, identifier: str) -> tuple:
    composite = get_composite(session, root_id, identifier)
    generation = get_generation(session, root_id, composite.image_set_generation_id)
    if composite.image_set_item_id != item_id or generation.context_id != context_id:
        raise ExecutionConflict("成图版本不属于当前稿和图片槽位")
    artifact = session.get(ExecutionArtifact, composite.artifact_id)
    if not artifact or artifact.availability != "available" or artifact.sha256 != composite.output_sha256:
        raise ExecutionConflict("所选成图文件不可用")
    return composite, artifact


def build_inputs(
    session: Session,
    root_id: str,
    context_id: str,
    item_id: str,
    task: str,
    *,
    draft_id: str | None = None,
    draft_version: int | None = None,
    revision_id: str | None = None,
    revision_version: int | None = None,
    composite_id: str | None = None,
    include_reference: bool = False,
) -> dict:
    require_workflow_enabled()
    require_execution_enabled()
    root = get_image_set(session, root_id)
    require_unarchived(root)
    context = get_context(session, root_id, context_id)
    draft = slot_workflows.get_draft(session, root_id, context_id, item_id)
    inputs = context.snapshot_json
    specification = next(item for item in inputs["items"] if item["item_id"] == item_id)
    if task == "result_review":
        from productflow_backend.application.image_sets.result_reviews import provider_snapshot

        provider = provider_snapshot(session)
    else:
        provider = snapshot_text_analysis_provider(session)
    validate_real_budget(session, provider)
    assets = []
    for index, source in enumerate(inputs["product_assets"] if task != "result_review" else []):
        asset = get_asset(session, root_id, source["asset_id"])
        if asset.normalized_sha256 != source["sha256"]:
            raise ExecutionConflict("已保存的商品依据摘要不一致")
        assets.append(
            {
                "id": asset.id,
                "role": "product_original" if index == 0 else "product_angle",
                "normalized_path": asset.normalized_path,
                "normalized_sha256": asset.normalized_sha256,
                "width": asset.width,
                "height": asset.height,
            }
        )
    values = {
        "image_set_workflow_task": task,
        "image_set_id": root_id,
        "context_id": context_id,
        "context_input_hash": context.input_hash,
        "source_draft_revision": context.source_draft_revision,
        "item_id": item_id,
        "language": context.language,
        "platform": inputs["platform"],
        "product_info_text": inputs["product_info_text"],
        "user_supplementary_input": inputs["user_supplementary_input"],
        "specification": specification,
        "assets": assets,
        "provider": provider,
        "slot_draft_id": None,
        "draft_row_version": None,
        "draft_input_hash": None,
        "reference_asset_id": None,
        "reference_sha256": None,
        "revision_draft_id": None,
        "revision_row_version": None,
        "revision_input_hash": None,
        "composite_id": None,
        "source_composite_id": None,
        "source_prompt_version_id": None,
        "copy": draft.copy_text,
        "visual_prompt": draft.visual_prompt,
        "feedback": "",
        **rules(task),
    }
    if task in {"reference_analysis", "prompt_rewrite"}:
        if draft.id != draft_id:
            raise ExecutionConflict("图片草稿已变化，请刷新后核验")
        require_version(draft.row_version, draft_version)
        values.update(
            slot_draft_id=draft.id,
            draft_row_version=draft.row_version,
            draft_input_hash=draft.input_hash,
            source_prompt_version_id=draft.selected_prompt_version_id,
        )
    if task == "reference_analysis":
        require_current_context(root, context)
        if not draft.reference_asset_id:
            raise ExecutionConflict("请先选择并保存本图目标图")
        reference = get_reference(session, root_id, draft.reference_asset_id)
        values.update(reference_asset_id=reference.id, reference_sha256=reference.sha256)
        assets.append(
            {
                "id": reference.id,
                "role": "target_reference",
                "normalized_path": reference.storage_path,
                "normalized_sha256": reference.sha256,
                "width": reference.width,
                "height": reference.height,
            }
        )
    else:
        revision = None
        if task == "prompt_rewrite":
            revision = image_revisions.get_draft(session, root_id, revision_id)
            require_version(revision.row_version, revision_version)
            if (
                revision.context_id != context_id
                or revision.image_set_item_id != item_id
                or revision.accepted_operation_id
            ):
                raise ExecutionConflict("改稿来源不属于当前稿或已提交图片任务")
            if not revision.natural_language_feedback.strip():
                raise ExecutionConflict("请先保存本次修改要求")
            composite_id = revision.source_composite_id
            values.update(
                revision_draft_id=revision.id,
                revision_row_version=revision.row_version,
                revision_input_hash=revision_hash(revision),
                source_composite_id=composite_id,
                source_prompt_version_id=revision.selected_prompt_version_id,
                copy=revision.copy_override if revision.copy_override is not None else draft.copy_text,
                visual_prompt=revision.prompt,
                feedback=revision.natural_language_feedback,
            )
            from productflow_backend.application.image_sets.revision_sources import inherited_inputs

            source = inherited_inputs(session, get_composite(session, root_id, composite_id))
            values.update(source_copy=source.get("copy", source.get("composition", {}).get("copy", "")),
                          source_visual_prompt=source["user_prompt"])
        composite, artifact = composite_source(session, root_id, context_id, item_id, composite_id)
        if task == "result_review":
            values["composite_id"] = composite.id
            from productflow_backend.application.image_sets.result_reviews import source_inputs

            values.update(source_inputs(session, composite, include_reference=include_reference))
            assets = values["assets"]
        assets.append(
            {
                "id": composite.id,
                "role": "selected_composite",
                "normalized_path": artifact.storage_path,
                "normalized_sha256": artifact.sha256,
                "mime_type": artifact.mime_type,
                "width": artifact.width,
                "height": artifact.height,
            }
        )
    return WorkflowTextInput.model_validate(values).model_dump(mode="json")


def prepare_inputs(session: Session, *args, **kwargs) -> dict:
    snapshot = build_inputs(session, *args, **kwargs)
    session.rollback()
    contents = read_analysis_images(snapshot)
    if snapshot["image_set_workflow_task"] == "result_review":
        from productflow_backend.infrastructure.image.review_inspection import inspect_review_image

        index = next(i for i, asset in enumerate(snapshot["assets"]) if asset["role"] == "selected_composite")
        snapshot["review_file_facts"] = inspect_review_image(contents[index], snapshot["review_specification"])
    return WorkflowTextInput.model_validate(snapshot).model_dump(mode="json")


def source_matches(session: Session, snapshot: dict) -> bool:
    """No provider resolution or file I/O: compare accepted identities before a retry or candidate projection."""
    root_id, context_id, item_id = (snapshot[key] for key in ("image_set_id", "context_id", "item_id"))
    context = get_context(session, root_id, context_id)
    if context.input_hash != snapshot["context_input_hash"]:
        return False
    task = snapshot["image_set_workflow_task"]
    if task == "reference_analysis" and get_image_set(session, root_id).draft_revision != context.source_draft_revision:
        return False
    if snapshot["slot_draft_id"]:
        draft = slot_workflows.get_draft(session, root_id, context_id, item_id)
        if (draft.id, draft.row_version, draft.input_hash) != (
            snapshot["slot_draft_id"],
            snapshot["draft_row_version"],
            snapshot["draft_input_hash"],
        ):
            return False
        if task == "reference_analysis":
            if draft.reference_asset_id != snapshot["reference_asset_id"]:
                return False
            if get_reference(session, root_id, draft.reference_asset_id).sha256 != snapshot["reference_sha256"]:
                return False
    if snapshot["revision_draft_id"]:
        revision = image_revisions.get_draft(session, root_id, snapshot["revision_draft_id"])
        if revision_hash(revision) != snapshot["revision_input_hash"]:
            return False
    return True
