"""Register a model-rendered poster without inventing editable local layers."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
)


def register_native_result(
    session: Session, operation: ExecutionOperation, attempt: ExecutionAttempt, artifact: ExecutionArtifact,
) -> None:
    if session.scalar(select(CompositeVersion.id).where(CompositeVersion.artifact_id == artifact.id)):
        return
    version = 1 + (session.scalar(select(func.max(CompositeVersion.version_no)).where(
        CompositeVersion.image_set_item_id == operation.image_set_item_id,
    )) or 0)
    session.add(CompositeVersion(
        image_set_id=operation.image_set_id, image_set_item_id=operation.image_set_item_id,
        image_set_generation_id=operation.image_set_generation_id,
        image_set_generation_item_id=operation.image_set_generation_item_id,
        render_mode="native", artifact_id=artifact.id,
        execution_attempt_id=attempt.id, origin_base_attempt_id=attempt.id,
        input_sha256=operation.input_hash, output_sha256=artifact.sha256, version_no=version,
        parent_composite_id=operation.input_snapshot_json.get("source_composite_id"),
        is_original_composite=operation.purpose == "initial",
        layout_report_json={"renderer": "native-image-v1", "text_editable": False,
                            "actual_width": artifact.width, "actual_height": artifact.height},
    ))
    session.flush()
