"""Run through verify_image_set_workflows.py: real PG, no HTTP/provider/queue processes."""

from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from threading import Barrier

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from workflow_schema_history import history_snapshot, seed_history

from alembic import command
from productflow_backend.application.image_sets.workflow_items import ensure_workflow_items
from productflow_backend.config import get_settings
from productflow_backend.domain.image_set_workflows import WorkflowContextSnapshot
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.base import utcnow
from productflow_backend.infrastructure.db.composition_models import CompositeVersion
from productflow_backend.infrastructure.db.execution_models import (
    ExecutionArtifact,
    ExecutionAttempt,
    ExecutionOperation,
    ExecutionStage,
)
from productflow_backend.infrastructure.db.image_set_generation_models import (
    ImageSetGeneration,
    ImageSetGenerationItem,
    ImageSetItem,
)
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAsset
from productflow_backend.infrastructure.db.image_set_result_models import ImageSetImageRevisionDraft
from productflow_backend.infrastructure.db.image_set_workflow_models import (
    ImageSetReferenceAsset,
    ImageSetResultReview,
    ImageSetSlotDraft,
    ImageSetSlotPromptVersion,
    ImageSetWorkflowContext,
)

DIGEST = "a" * 64


@pytest.fixture(scope="module")
def engine():
    path = os.environ.get("PF_WORKFLOW_SCHEMA_EVIDENCE")
    if not path:
        pytest.skip("Requires explicitly registered mock task database runner")
    contract = json.loads(Path(os.environ["PF_RUNTIME_CONTRACT"]).read_text())
    assert contract["mock_only"] and contract["role"] == "migrate"
    database = sa.create_engine(get_settings().database_url)
    assert database.url.database == contract["database"]["name"]
    evidence = Path(path)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    report_path = evidence / "migration.json"
    baseline_path = evidence / "0045.json"
    if not baseline_path.exists():
        assert not sa.inspect(database).has_table("alembic_version"), "Retain unexpected state for inspection"
        command.upgrade(config, "20261204_0045")
        files = seed_history(database, evidence)
        columns, before = history_snapshot(database)
        baseline_path.write_text(json.dumps({"columns": columns, "before": before, "files": files}), encoding="utf-8")
    baseline = json.loads(baseline_path.read_text())
    command.upgrade(config, "20261210_0046")
    _, after = history_snapshot(database, baseline["columns"])
    assert after == baseline["before"]
    for filename, digest in baseline["files"].items():
        assert hashlib.sha256((evidence / filename).read_bytes()).hexdigest() == digest
    report_path.write_text(
        json.dumps({**baseline, "after": after, "head": "20261210_0046", "requests_made": 0}, indent=2),
        encoding="utf-8",
    )
    yield database
    database.dispose()


@pytest.fixture
def session(engine):
    with Session(engine) as session:
        yield session
        session.rollback()


@contextmanager
def rejected(session, match):
    with pytest.raises(IntegrityError, match=match), session.begin_nested():
        yield
        session.flush()


def add(session, model, **values):
    row = model(**values)
    session.add(row)
    session.flush()
    return row


def context(session):
    root = add(session, ImageSet, draft_json=ImageSetDraft().model_dump())
    asset = add(
        session,
        ImageSetAsset,
        image_set_id=root.id,
        filename="synthetic.png",
        original_path=f"{root.id}/raw",
        normalized_path=f"{root.id}/normalized",
        original_sha256=DIGEST,
        normalized_sha256=DIGEST,
        byte_size=1,
        mime_type="image/png",
        width=64,
        height=64,
        position=0,
    )
    items = ensure_workflow_items(session, root.id, [("selling", 1), ("white", 1)])
    snapshot = WorkflowContextSnapshot(
        language="zh",
        source_draft_revision=1,
        source_root_version=1,
        product_assets=[{"asset_id": asset.id, "sha256": DIGEST}],
        product_info_text="可见商品",
        platform="Shopee",
        market="MY",
        items=[
            {"item_id": item.id, "kind": item.kind, "number": item.number, "width": 800, "height": 800}
            for item in items
        ],
    ).model_dump(mode="json")
    ctx = add(
        session,
        ImageSetWorkflowContext,
        image_set_id=root.id,
        language="zh",
        source_draft_revision=1,
        source_root_version=1,
        snapshot_json=snapshot,
        input_hash=canonical_hash(snapshot),
    )
    reference = add(
        session,
        ImageSetReferenceAsset,
        image_set_id=root.id,
        original_filename="reference.png",
        storage_path=f"{root.id}/reference",
        sha256=DIGEST,
        original_sha256=DIGEST,
        width=64,
        height=64,
        byte_size=1,
        mime_type="image/png",
    )
    drafts = [
        add(
            session,
            ImageSetSlotDraft,
            image_set_id=root.id,
            context_id=ctx.id,
            item_id=item.id,
            language="zh",
            reference_asset_id=reference.id,
            input_hash=DIGEST,
        )
        for item in items
    ]
    return root, ctx, items, reference, drafts


def text_values(ctx, draft, **changes):
    snapshot = {
        "image_set_workflow_task": "reference_analysis",
        "context_id": ctx.id,
        "image_set_id": ctx.image_set_id,
        "item_id": draft.item_id,
        "slot_draft_id": draft.id,
        "language": ctx.language,
        "context_input_hash": ctx.input_hash,
        "reference_asset_id": draft.reference_asset_id,
        "reference_sha256": DIGEST,
        "draft_row_version": draft.row_version,
    }
    return {
        "kind": "text",
        "purpose": "text",
        "source_kind": "image_set",
        "image_set_id": ctx.image_set_id,
        "image_set_context_id": ctx.id,
        "image_set_item_id": draft.item_id,
        "image_set_workflow_task": "reference_analysis",
        "image_set_slot_draft_id": draft.id,
        "release_id": "s1-schema-test",
        "authorization_snapshot_json": {"fixture": True},
        "input_snapshot_json": snapshot,
        "input_hash": canonical_hash(snapshot),
        **changes,
    }


def prompt_values(ctx, draft, **changes):
    return {
        "image_set_id": ctx.image_set_id,
        "context_id": ctx.id,
        "item_id": draft.item_id,
        "language": "zh",
        "slot_draft_id": draft.id,
        "reference_asset_id": draft.reference_asset_id,
        "source": "manual",
        "copy_text": "",
        "visual_prompt": "",
        "input_hash": draft.input_hash,
        "result_json": {},
        "rules_version": "s1",
        "rules_sha256": DIGEST,
        **changes,
    }


def test_stable_slots_and_cross_scope_guards(session):
    root, ctx, items, reference, drafts = context(session)
    other, other_ctx, other_items, other_ref, _ = context(session)
    assert [row.id for row in ensure_workflow_items(session, root.id, [("white", 1), ("selling", 1)])] == [
        items[1].id,
        items[0].id,
    ]
    assert ensure_workflow_items(session, root.id, [("white", 1)])[0].id == items[1].id
    assert (
        session.scalar(sa.select(sa.func.count()).select_from(ImageSetItem).where(ImageSetItem.image_set_id == root.id))
        == 2
    )
    with rejected(session, "uq_image_set_item_position"):
        session.add(ImageSetItem(image_set_id=root.id, kind="selling", number=1))
    ctx = add(
        session,
        ImageSetWorkflowContext,
        image_set_id=root.id,
        language="zh",
        source_draft_revision=1,
        source_root_version=1,
        snapshot_json=ctx.snapshot_json,
        input_hash=ctx.input_hash,
    )
    for changes, message in [
        ({"reference_asset_id": other_ref.id}, "fk_is_draft_reference"),
        ({"context_id": other_ctx.id}, "image_set_workflow_context_slot"),
        ({"item_id": other_items[0].id}, "image_set_workflow_context_slot"),
        ({"language": "ms"}, "fk_is_draft_context"),
    ]:
        with rejected(session, message):
            session.add(
                ImageSetSlotDraft(
                    **{
                        "image_set_id": root.id,
                        "context_id": ctx.id,
                        "item_id": items[0].id,
                        "language": "zh",
                        "input_hash": DIGEST,
                        **changes,
                    }
                )
            )
    add(
        session,
        ImageSetSlotDraft,
        image_set_id=root.id,
        context_id=ctx.id,
        item_id=items[0].id,
        language="zh",
        input_hash=DIGEST,
    )
    with rejected(session, "uq_is_slot_draft_context_item"):
        session.add(
            ImageSetSlotDraft(
                image_set_id=root.id, context_id=ctx.id, item_id=items[0].id, language="zh", input_hash=DIGEST
            )
        )
    with rejected(session, "image_set_workflow_immutable"):
        session.execute(
            sa.update(ImageSetWorkflowContext).where(ImageSetWorkflowContext.id == ctx.id).values(input_hash="b" * 64)
        )
    with rejected(session, "image_set_workflow_immutable"):
        session.delete(reference)


def test_prompt_provenance_confirmation_and_invalidation(session):
    _, ctx, _, _, drafts = context(session)
    draft = drafts[0]
    prompt = add(session, ImageSetSlotPromptVersion, **prompt_values(ctx, draft))
    with rejected(session, "image_set_slot_draft_identity"):
        session.execute(
            sa.update(ImageSetSlotDraft)
            .where(ImageSetSlotDraft.id == draft.id)
            .values(copy_text="stale concurrent write")
        )
    draft.selected_prompt_version_id = draft.confirmed_prompt_version_id = prompt.id
    draft.row_version += 1
    session.flush()
    with rejected(session, "image_set_slot_confirmation_stale"):
        session.execute(
            sa.update(ImageSetSlotDraft)
            .where(ImageSetSlotDraft.id == draft.id)
            .values(copy_text="changed", row_version=draft.row_version + 1)
        )
    draft.confirmed_prompt_version_id = None
    draft.copy_text = "changed"
    draft.row_version += 1
    session.flush()
    with rejected(session, "image_set_workflow_immutable"):
        session.execute(
            sa.update(ImageSetSlotPromptVersion)
            .where(ImageSetSlotPromptVersion.id == prompt.id)
            .values(copy_text="overwrite")
        )
    op = add(session, ExecutionOperation, **text_values(ctx, draft))
    attempt = add(session, ExecutionAttempt, operation_id=op.id)
    result = prompt_values(
        ctx, draft, source="reference_analysis", operation_id=op.id, attempt_id=attempt.id, input_hash=op.input_hash
    )
    with rejected(session, "image_set_workflow_result_source"):
        session.add(ImageSetSlotPromptVersion(**{**result, "input_hash": DIGEST}))
    add(session, ImageSetSlotPromptVersion, **result)


def test_scoped_text_constraints_and_legacy_root_exclusion(session):
    root, ctx, items, _, drafts = context(session)
    first = add(session, ExecutionOperation, **text_values(ctx, drafts[0]))
    add(session, ExecutionOperation, **text_values(ctx, drafts[1]))
    with rejected(session, "uq_is_slot_active_preparation"):
        session.add(ExecutionOperation(**text_values(ctx, drafts[0])))
    for changes, message in [
        ({"image_set_workflow_task": None}, "image_set_workflow_task_missing"),
        ({"input_snapshot_json": {}}, "image_set_workflow_task_snapshot"),
        ({"purpose": "reference_analysis"}, "ck_image_set_operation_position"),
    ]:
        with rejected(session, message):
            session.add(ExecutionOperation(**text_values(ctx, drafts[0], **changes)))
    legacy = {
        "kind": "text",
        "purpose": "text",
        "source_kind": "image_set",
        "image_set_id": root.id,
        "release_id": "s1",
        "authorization_snapshot_json": {},
        "input_snapshot_json": {},
        "input_hash": DIGEST,
    }
    add(session, ExecutionOperation, **legacy)
    with rejected(session, "uq_image_set_active_analysis"):
        session.add(ExecutionOperation(**legacy))
    with rejected(session, "image_set_workflow_root_pointer"):
        session.execute(sa.update(ImageSet).where(ImageSet.id == root.id).values(active_analysis_operation_id=first.id))
        session.execute(sa.text("SET CONSTRAINTS is_workflow_root_guard IMMEDIATE"))


def test_generation_mode_and_position_source(session):
    root, ctx, items, _, drafts = context(session)
    values = {
        "image_set_id": root.id,
        "context_id": ctx.id,
        "workflow_mode": "reference_guided",
        "language": "zh",
        "snapshot_json": {},
        "input_hash": DIGEST,
        "accepted_by_label": "schema test",
    }
    for changes, message in [
        ({"workflow_mode": "planned"}, "ck_is_generation_source"),
        ({"context_id": None}, "ck_is_generation_source"),
        ({"language": "ms"}, "fk_is_generation_context"),
    ]:
        with rejected(session, message):
            session.add(ImageSetGeneration(**{**values, **changes}))
    generation = add(session, ImageSetGeneration, **values)
    position_values = {
        "image_set_id": root.id,
        "generation_id": generation.id,
        "item_id": items[0].id,
        "snapshot_json": {},
        "input_hash": DIGEST,
    }
    with rejected(session, "image_set_workflow_position_mode"):
        session.add(ImageSetGenerationItem(**position_values))
    position = add(session, ImageSetGenerationItem, **position_values, context_id=ctx.id, language="zh")
    add(session, ExecutionOperation, **text_values(ctx, drafts[0]))
    image = {
        "kind": "image",
        "purpose": "initial",
        "source_kind": "image_set",
        "image_set_id": root.id,
        "image_set_item_id": items[0].id,
        "image_set_generation_id": generation.id,
        "image_set_generation_item_id": position.id,
        "release_id": "s1",
        "authorization_snapshot_json": {},
        "input_snapshot_json": {},
        "input_hash": DIGEST,
    }
    with rejected(session, "image_set_workflow_initial_confirmation"):
        session.add(ExecutionOperation(**image))
    prompt = add(session, ImageSetSlotPromptVersion, **prompt_values(ctx, drafts[0]))
    drafts[0].selected_prompt_version_id = drafts[0].confirmed_prompt_version_id = prompt.id
    drafts[0].row_version += 1
    session.flush()
    position.confirmed_prompt_version_id = prompt.id
    position.snapshot_json = {"context_id": ctx.id, "confirmed_prompt_version_id": prompt.id}
    position.input_hash = canonical_hash(position.snapshot_json)
    position.row_version += 1
    session.flush()
    image.update(input_snapshot_json=position.snapshot_json, input_hash=position.input_hash)
    operation = add(session, ExecutionOperation, **image)
    with rejected(session, "uq_image_set_item_active_operation|uq_image_set_item_initial_operation"):
        session.add(ExecutionOperation(**image))
    position.latest_operation_id = operation.id
    session.flush()
    with rejected(session, "image_set_workflow_position_immutable"):
        session.execute(
            sa.update(ImageSetGenerationItem).where(ImageSetGenerationItem.id == position.id).values(input_hash=DIGEST)
        )


def composite(session, ctx, draft):
    prompt = add(session, ImageSetSlotPromptVersion, **prompt_values(ctx, draft))
    draft.selected_prompt_version_id = draft.confirmed_prompt_version_id = prompt.id
    draft.row_version += 1
    session.flush()
    generation = add(
        session,
        ImageSetGeneration,
        image_set_id=ctx.image_set_id,
        context_id=ctx.id,
        workflow_mode="reference_guided",
        language="zh",
        snapshot_json={},
        input_hash=DIGEST,
        accepted_by_label="schema test",
        state="finished",
    )
    snapshot = {"render_mode": "native", "context_id": ctx.id, "confirmed_prompt_version_id": prompt.id}
    digest = canonical_hash(snapshot)
    position = add(
        session,
        ImageSetGenerationItem,
        image_set_id=ctx.image_set_id,
        generation_id=generation.id,
        item_id=draft.item_id,
        context_id=ctx.id,
        language="zh",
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
        release_id="s1",
        authorization_snapshot_json={},
        input_snapshot_json=snapshot,
        input_hash=digest,
        state="succeeded",
    )
    position.latest_operation_id = operation.id
    session.flush()
    attempt = add(session, ExecutionAttempt, operation_id=operation.id)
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
    artifact = add(
        session,
        ExecutionArtifact,
        attempt_id=attempt.id,
        stage_id=stage.id,
        asset_kind="native_image",
        storage_path=f"synthetic/{attempt.id}.png",
        sha256=DIGEST,
        byte_size=1,
        mime_type="image/png",
        width=800,
        height=800,
    )
    return add(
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
        output_sha256=DIGEST,
        version_no=1,
        is_original_composite=True,
        layout_report_json={},
    )


def test_review_exact_composite_and_revision_lineage(session):
    _, ctx, _, _, drafts = context(session)
    first, second = [composite(session, ctx, draft) for draft in drafts]
    revision = add(
        session,
        ImageSetImageRevisionDraft,
        image_set_id=ctx.image_set_id,
        source_composite_id=first.id,
        context_id=ctx.id,
        image_set_item_id=drafts[0].item_id,
        prompt="保持商品",
        selected_asset_ids_json=[],
        natural_language_feedback="改为浅色背景",
    )
    with rejected(session, "image_set_workflow_revision_source"):
        session.add(
            ImageSetImageRevisionDraft(
                image_set_id=ctx.image_set_id,
                source_composite_id=second.id,
                context_id=ctx.id,
                image_set_item_id=drafts[0].item_id,
                prompt="保持商品",
                selected_asset_ids_json=[],
            )
        )
    with rejected(session, "image_set_workflow_revision_stale"):
        session.execute(
            sa.update(ImageSetImageRevisionDraft)
            .where(ImageSetImageRevisionDraft.id == revision.id)
            .values(natural_language_feedback="stale edit")
        )
    values = text_values(ctx, drafts[0])
    snapshot = {
        **values["input_snapshot_json"],
        "image_set_workflow_task": "prompt_rewrite",
        "revision_draft_id": revision.id,
    }
    values.update(
        image_set_workflow_task="prompt_rewrite",
        image_set_revision_draft_id=revision.id,
        input_snapshot_json=snapshot,
        input_hash=canonical_hash(snapshot),
    )
    rewrite = add(session, ExecutionOperation, **values)
    rewrite_attempt = add(session, ExecutionAttempt, operation_id=rewrite.id)
    rewritten = add(
        session,
        ImageSetSlotPromptVersion,
        **prompt_values(
            ctx,
            drafts[0],
            source="prompt_rewrite",
            revision_draft_id=revision.id,
            operation_id=rewrite.id,
            attempt_id=rewrite_attempt.id,
            input_hash=rewrite.input_hash,
        ),
    )
    revision.selected_prompt_version_id = rewritten.id
    revision.row_version += 1
    session.flush()
    review = text_values(
        ctx,
        drafts[0],
        image_set_workflow_task="result_review",
        image_set_slot_draft_id=None,
        image_set_review_composite_id=first.id,
    )
    snapshot = {
        "image_set_workflow_task": "result_review",
        "context_id": ctx.id,
        "image_set_id": ctx.image_set_id,
        "item_id": first.image_set_item_id,
        "language": "zh",
        "context_input_hash": ctx.input_hash,
        "composite_id": first.id,
    }
    review.update(input_snapshot_json=snapshot, input_hash=canonical_hash(snapshot))
    check = add(session, ExecutionOperation, **review)
    with rejected(session, "uq_is_composite_active_review"):
        session.add(ExecutionOperation(**review))
    with rejected(session, "image_set_workflow_review_owner"):
        bad_snapshot = {**snapshot, "composite_id": second.id}
        session.add(
            ExecutionOperation(
                **{
                    **review,
                    "image_set_review_composite_id": second.id,
                    "input_snapshot_json": bad_snapshot,
                    "input_hash": canonical_hash(bad_snapshot),
                }
            )
        )
    attempt = add(session, ExecutionAttempt, operation_id=check.id)
    report = {
        "composite_id": first.id,
        "items": [
            {"category": "structure", "status": "unverifiable", "evidence": "原图未展示内部", "suggestion": "补充证据"}
        ],
    }
    result = dict(
        image_set_id=ctx.image_set_id,
        context_id=ctx.id,
        item_id=first.image_set_item_id,
        language="zh",
        composite_id=first.id,
        operation_id=check.id,
        attempt_id=attempt.id,
        input_hash=check.input_hash,
        rules_version="s1",
        rules_sha256=DIGEST,
        report_json=report,
    )
    with rejected(session, "image_set_workflow_review_source"):
        session.add(ImageSetResultReview(**{**result, "composite_id": second.id}))
    stored = add(session, ImageSetResultReview, **result)
    with rejected(session, "image_set_workflow_immutable"):
        session.execute(
            sa.update(ImageSetResultReview).where(ImageSetResultReview.id == stored.id).values(report_json={})
        )
    # A review and preparation do not occupy the image admission index.
    add(
        session,
        ExecutionOperation,
        kind="image",
        purpose="revision",
        source_kind="image_set",
        image_set_id=ctx.image_set_id,
        image_set_item_id=first.image_set_item_id,
        image_set_generation_id=first.image_set_generation_id,
        image_set_generation_item_id=first.image_set_generation_item_id,
        release_id="s1",
        authorization_snapshot_json={},
        input_snapshot_json={},
        input_hash=DIGEST,
    )


def test_postgres_concurrent_slot_allocation_and_text_admission(engine):
    with Session(engine) as session, session.begin():
        root, ctx, _, _, drafts = context(session)
        root_id, data = root.id, text_values(ctx, drafts[0])
    barrier = Barrier(2)

    def allocate(_):
        barrier.wait(timeout=10)
        with Session(engine) as session, session.begin():
            return ensure_workflow_items(session, root_id, [("scene", 1)])[0].id

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert len(set(pool.map(allocate, range(2)))) == 1

    def accept(_):
        barrier.wait(timeout=10)
        try:
            with Session(engine) as session, session.begin():
                add(session, ExecutionOperation, **data)
            return "accepted"
        except IntegrityError as exc:
            assert "uq_is_slot_active_preparation" in str(exc)
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(accept, range(2))) == ["accepted", "conflict"]
