"""Explicit synthetic history for scoped text tests; this is not S6 image-admission evidence."""

from __future__ import annotations

from datetime import timedelta
from io import BytesIO

from PIL import Image

from productflow_backend.application.image_sets.analysis import asset_snapshot
from productflow_backend.config import get_settings
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
)
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGeneration, ImageSetGenerationItem
from productflow_backend.infrastructure.db.image_set_models import ImageSetAsset
from productflow_backend.infrastructure.db.image_set_result_models import ImageSetImageRevisionDraft
from productflow_backend.infrastructure.db.image_set_workflow_models import (
    ImageSetSlotDraft,
    ImageSetSlotPromptVersion,
    ImageSetWorkflowContext,
)
from productflow_backend.infrastructure.storage import LocalStorage


def add(session, model, **values):
    row = model(**values)
    session.add(row)
    session.flush()
    return row


def native_history(session, context_id: str, draft_id: str) -> tuple[str, str]:
    ctx = session.get(ImageSetWorkflowContext, context_id)
    draft = session.get(ImageSetSlotDraft, draft_id)
    prompt = add(
        session,
        ImageSetSlotPromptVersion,
        image_set_id=ctx.image_set_id,
        context_id=ctx.id,
        item_id=draft.item_id,
        language=ctx.language,
        slot_draft_id=draft.id,
        reference_asset_id=draft.reference_asset_id,
        source="manual",
        copy_text=draft.copy_text,
        visual_prompt=draft.visual_prompt,
        input_hash=draft.input_hash,
        result_json={},
        rules_version="synthetic_fixture",
        rules_sha256=canonical_hash("synthetic fixture"),
    )
    draft.selected_prompt_version_id = draft.confirmed_prompt_version_id = prompt.id
    draft.row_version += 1
    session.flush()
    generation = add(
        session,
        ImageSetGeneration,
        image_set_id=ctx.image_set_id,
        context_id=ctx.id,
        workflow_mode="reference_guided",
        language=ctx.language,
        snapshot_json={},
        input_hash=canonical_hash({}),
        accepted_by_label="explicit synthetic fixture",
        state="finished",
    )
    assets = [
        asset_snapshot(session.get(ImageSetAsset, source["asset_id"])) for source in ctx.snapshot_json["product_assets"]
    ]
    snapshot = {
        "render_mode": "native",
        "context_id": ctx.id,
        "confirmed_prompt_version_id": prompt.id,
        "assets": assets,
        "language": ctx.language,
        "copy": "已确认文字",
        "user_prompt": "已确认画面",
        "source_draft_revision": ctx.source_draft_revision,
    }
    digest = canonical_hash(snapshot)
    position = add(
        session,
        ImageSetGenerationItem,
        image_set_id=ctx.image_set_id,
        generation_id=generation.id,
        item_id=draft.item_id,
        context_id=ctx.id,
        language=ctx.language,
        confirmed_prompt_version_id=prompt.id,
        snapshot_json=snapshot,
        input_hash=digest,
    )
    operation = add(
        session,
        ExecutionOperation,
        kind="image",
        purpose="initial",
        source_kind="image_set",
        image_set_id=ctx.image_set_id,
        image_set_item_id=draft.item_id,
        image_set_generation_id=generation.id,
        image_set_generation_item_id=position.id,
        release_id=get_settings().execution_release_id,
        authorization_snapshot_json={"fixture": "synthetic history only"},
        input_snapshot_json=snapshot,
        input_hash=digest,
        state="succeeded",
    )
    position.latest_operation_id = operation.id
    session.flush()
    attempt = add(
        session,
        ExecutionAttempt,
        operation_id=operation.id,
        initial_outcome="succeeded",
        resolved_outcome="succeeded",
        terminal_at=utcnow(),
    )
    stage = add(
        session,
        ExecutionStage,
        attempt_id=attempt.id,
        stage_key="image",
        kind="model_image",
        state="succeeded",
        next_delivery_check_at=utcnow(),
        queue_deadline_at=utcnow() + timedelta(hours=1),
        input_hash=digest,
    )
    stream = BytesIO()
    Image.new("RGB", (assets[0]["width"], assets[0]["height"]), "blue").save(stream, format="PNG")
    content = stream.getvalue()
    path = f"artifacts/synthetic/workflow/{attempt.id}.png"
    _, image_hash = LocalStorage().save_execution_bytes(path, content)
    artifact = add(
        session,
        ExecutionArtifact,
        attempt_id=attempt.id,
        stage_id=stage.id,
        asset_kind="native_image",
        storage_path=path,
        sha256=image_hash,
        byte_size=len(content),
        mime_type="image/png",
        width=assets[0]["width"],
        height=assets[0]["height"],
        availability="available",
    )
    composite = add(
        session,
        CompositeVersion,
        image_set_id=ctx.image_set_id,
        image_set_item_id=draft.item_id,
        image_set_generation_id=generation.id,
        image_set_generation_item_id=position.id,
        artifact_id=artifact.id,
        render_mode="native",
        execution_attempt_id=attempt.id,
        origin_base_attempt_id=attempt.id,
        input_sha256=digest,
        output_sha256=image_hash,
        version_no=1,
        is_original_composite=True,
        layout_report_json={"synthetic_fixture": True},
    )
    revision = add(
        session,
        ImageSetImageRevisionDraft,
        image_set_id=ctx.image_set_id,
        context_id=ctx.id,
        image_set_item_id=draft.item_id,
        source_composite_id=composite.id,
        natural_language_feedback="只调整背景亮度，保留商品结构",
        prompt="已有修改提示词",
        copy_override="确认文字",
        selected_asset_ids_json=[asset["id"] for asset in assets],
    )
    return composite.id, revision.id
