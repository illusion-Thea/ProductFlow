"""Resolve a composite's real image inputs, including after local-only text edits."""

from __future__ import annotations

from copy import deepcopy

from sqlalchemy.orm import Session

from productflow_backend.application.image_sets.generation import BASE_INSTRUCTIONS
from productflow_backend.application.image_sets.rendering import COPY_LANGUAGES
from productflow_backend.domain.model_execution import ExecutionConflict
from productflow_backend.infrastructure.db.composition_models import (
    CompositeVersion,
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
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration
from productflow_backend.infrastructure.db.image_set_models import ImageSetAsset

REVISION_INSTRUCTIONS = (
    "第一张图片是用户选中的无字底图，作为本次画面调整依据；第二张是主商品原图，其余是同一商品的补充角度。"
    "商品事实只依据第二张及之后的商品原图，底图不能证明新结构或性能。保持商品比例、外观与关键结构；"
    "不推测未展示的背面、内部或功能。人物仅可为虚构AI人物，不复用真人面孔。"
    "只生成无营销文字的底图，不绘制营销文案、标题、水印或排版文字。按以下说明调整画面：\n"
)


def editable_prompt(snapshot: dict) -> str:
    if "user_prompt" in snapshot:
        return snapshot["user_prompt"]
    prompt = snapshot.get("base_prompt", "")
    suffix = "\n可读留白：" + snapshot.get("composition", {}).get("parameters", {}).get("negative_space", "")
    if snapshot.get("schema_version") == 1 and prompt.startswith(BASE_INSTRUCTIONS) and prompt.endswith(suffix):
        return prompt[len(BASE_INSTRUCTIONS):-len(suffix)]
    return prompt  # Preserve unrecognized historical text verbatim; never guess which wording to remove.


def image_operation(session: Session, composite: CompositeVersion) -> tuple[ExecutionArtifact, ExecutionOperation]:
    native = composite.render_mode == "native"
    base = session.get(ExecutionArtifact, composite.artifact_id if native else composite.base_artifact_id)
    attempt = session.get(ExecutionAttempt, base.attempt_id) if base else None
    operation = session.get(ExecutionOperation, attempt.operation_id) if attempt else None
    if (base is None or base.asset_kind != ("native_image" if native else "base_image")
            or operation is None or operation.kind != "image"
            or operation.image_set_id != composite.image_set_id
            or operation.image_set_item_id != composite.image_set_item_id):
        raise ExecutionConflict("所选版本的图片来源不完整，请核对历史")
    return base, operation


def inherited_inputs(session: Session, composite: CompositeVersion) -> dict:
    base, operation = image_operation(session, composite)
    if base.availability != "available":
        raise ExecutionConflict("所选版本的来源图片不可用")
    original = operation.input_snapshot_json
    pool = deepcopy(original.get("evidence_pool", original.get("assets", [])))
    if original.get("workflow_mode") == "reference_guided" and "evidence_pool" not in original:
        source_round = session.get(ImageSetGeneration, composite.image_set_generation_id)
        if source_round.context_id != original["context_id"]:
            raise ExecutionConflict("成图与商品依据工作稿不一致")
        # The initial request may have used only a subset; the immutable round retains the full original pool.
        pool = deepcopy(source_round.snapshot_json["assets"])
    if not pool or len(pool) > 6 or len({asset["id"] for asset in pool}) != len(pool):
        raise ExecutionConflict("所选版本缺少完整的历史商品原图记录")
    for frozen in pool:
        asset = session.get(ImageSetAsset, frozen["id"])
        if asset is None or asset.image_set_id != composite.image_set_id or any(
            getattr(asset, key) != frozen[key]
            for key in ("normalized_path", "normalized_sha256", "original_sha256", "width", "height")
        ):
            raise ExecutionConflict("历史商品原图归属或校验信息不一致")
    if composite.render_mode == "native":
        return {
            **({"workflow_mode": "reference_guided", "context_id": original["context_id"],
                "confirmed_prompt_version_id": original.get("confirmed_prompt_version_id"),
                "reference_compiler_version": original["reference_compiler_version"]}
               if original.get("workflow_mode") == "reference_guided" else {}),
            "render_mode": "native", "source_composite_id": composite.id, "source_operation_id": operation.id,
            "source_base": {key: getattr(base, key) for key in (
                "id", "sha256", "storage_path", "attempt_id", "byte_size", "mime_type", "width", "height",
            )},
            "evidence_pool": pool, "user_prompt": editable_prompt(original),
            "source_draft_revision": original.get("source_draft_revision"),
            "language": original["language"], "copy": original["copy"],
            "style_brief": original.get("style_brief", ""),
            "native_prompt_version": original.get("native_prompt_version", 1),
            "output_spec": {"width": base.width, "height": base.height},
        }
    text = session.get(TextLayerVersion, composite.text_layer_version_id)
    layout = session.get(LayoutVersion, composite.layout_version_id)
    template = session.get(CompositionTemplateVersion, layout.template_version_id)
    font = session.get(FontVersion, template.font_version_id)
    return {
        "source_composite_id": composite.id, "source_operation_id": operation.id,
        "source_base": {key: getattr(base, key) for key in (
            "id", "sha256", "storage_path", "attempt_id", "byte_size", "mime_type", "width", "height",
        )},
        "evidence_pool": pool, "user_prompt": editable_prompt(original),
        "source_draft_revision": original.get("source_draft_revision"),
        "language": next(key for key, value in COPY_LANGUAGES.items() if value == text.content_language),
        "composition": {
            "schema_version": 1, "parent_composite_id": composite.id,
            "parent_text_layer_id": text.id, "parent_layout_id": layout.id,
            "template": {"id": template.id, "sha256": template.sha256},
            "font": {key: getattr(font, key) for key in ("id", "sha256", "storage_path", "byte_size", "face_index")},
            "renderer": deepcopy(layout.renderer_config_json), "output_spec": deepcopy(layout.output_spec_json),
            "parameters": deepcopy(layout.resolved_params_json), "copy": text.source_copy_json["content"]["text"],
            "content_language": text.content_language,
        },
    }


def selected_evidence(pool: list[dict], ids: list[str]) -> list[dict]:
    if (not ids or len(ids) != len(set(ids)) or pool[0]["id"] not in ids
            or not set(ids).issubset({asset["id"] for asset in pool})):
        raise ExecutionConflict("请保留历史主商品原图，并仅选择此版本的补充原图")
    return [asset for asset in pool if asset["id"] in ids]
