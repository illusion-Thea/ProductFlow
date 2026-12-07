from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from itertools import product
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls, ready, run_local, run_model
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_image_revisions import confirm, revision
from test_image_set_native import native_ready as native_ready
from test_image_set_planning import choose, current, edit_entry, history, plan, save, submit
from test_image_set_slots import slot_path
from test_image_sets import create, headers

from productflow_backend.domain.errors import BusinessValidationError
from productflow_backend.domain.image_set_native import native_prompt
from productflow_backend.domain.image_set_plans import (
    PlanDocument,
    PlanEdits,
    apply_plan_edits,
    planning_input_hash,
)
from productflow_backend.domain.image_sets import ImageSetDraft
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation, RequestIdempotency
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetPlanVersion
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.presentation.schemas.image_sets import ImageSetCreateRequest, ImageSetUpdateRequest


def legacy_draft() -> dict:
    # The normalized 020912c draft contract, frozen independently of the patched model defaults.
    return {
        "platform": "TikTok Shop", "language": "zh",
        "info": dict.fromkeys(("name", "audience", "sellingPoints", "profile", "craft", "experience", "styling"), ""),
        "groups": {"main": True, "detail": True},
        "types": {kind: {"enabled": True, "count": count}
                  for kind, count in (("selling", 3), ("scene", 2), ("white", 1), ("detail", 4))},
        "sizes": {group: {"width": 2048, "height": 2048, "ratio": "1:1", "locked": True}
                  for group in ("main", "detail")},
    }


def test_missing_market_emits_combined_defaults_but_retains_legacy_request_hash():
    previous = legacy_draft()
    draft = ImageSetDraft.model_validate(previous)
    combined = {key: value for key, value in previous.items() if key != "info"}
    combined.update(market="ID", product_info_text="", user_supplementary_input="")
    assert draft.market == "ID" and draft.model_dump() == combined
    assert ImageSetDraft.model_validate_json(draft.model_dump_json()).model_dump() == combined
    request = ImageSetCreateRequest()
    assert request.model_dump() == {"draft": combined, "title": None}
    assert request.idempotency_payload() == {"draft": previous, "title": None}
    assert request.model_dump() == {"draft": combined, "title": None}  # Hashing does not mutate the request.
    assert canonical_hash(ImageSetUpdateRequest(expected_row_version=3).idempotency_payload()) == canonical_hash(
        {"draft": previous, "title": None, "expected_row_version": 3},
    )
    for mode in ("validation", "serialization"):
        schema = ImageSetDraft.model_json_schema(mode=mode)
        assert schema["additionalProperties"] is False
        assert schema["properties"]["market"]["enum"] == ["ID", "MY", "PH"]


@pytest.mark.parametrize("draft", [{}, {"info": {"name": "旧客户端商品"}}])
def test_request_hash_preserves_legacy_defaults_and_all_explicit_markets(draft):
    expected = legacy_draft()
    expected["info"].update(draft.get("info", {}))
    request = ImageSetCreateRequest.model_validate({"draft": draft})
    assert request.idempotency_payload() == {"draft": expected, "title": None}
    for market in ("ID", "MY", "PH"):
        explicit = ImageSetCreateRequest.model_validate({"draft": {**draft, "market": market}})
        assert explicit.idempotency_payload() == {"draft": {**expected, "market": market}, "title": None}


@pytest.mark.parametrize("market", ["ID", "MY", "PH"])
def test_explicit_market_survives_read_edit_and_omitted_legacy_save(client, market):
    root = create(client, draft={"market": market})
    path = f"/api/image-sets/{root['id']}"
    loaded = client.get(path).json()
    assert loaded["draft"]["market"] == market
    loaded["draft"]["product_info_text"] = "只修改其他字段"
    saved = client.patch(path, headers=headers(), json={
        "expected_row_version": loaded["row_version"], "draft": loaded["draft"],
    })
    assert saved.status_code == 200 and saved.json()["draft"]["market"] == market
    legacy = legacy_draft()
    legacy["info"]["craft"] = "旧客户端缺少市场字段"
    key = headers()
    payload = {"expected_row_version": saved.json()["row_version"], "draft": legacy}
    omitted = client.patch(path, headers=key, json=payload)
    assert omitted.status_code == 200 and omitted.json()["draft"]["market"] == market
    assert client.patch(path, headers=key, json=payload).json() == omitted.json()
    assert client.patch(path, headers=headers(), json=payload).status_code == 409
    with get_session_factory()() as session:
        assert session.get(ImageSet, root["id"]).draft_json["market"] == market
        receipt = session.scalar(select(RequestIdempotency).where(
            RequestIdempotency.idempotency_key == key["Idempotency-Key"],
        ))
        assert receipt.payload_sha256 == canonical_hash({**payload, "title": None})
    assert count_calls() == 0


@pytest.mark.parametrize("change", [{"market": None}, {"market": "US"}, {"market": "MY", "unknown": 1}])
def test_invalid_market_and_unknown_fields_cannot_write(client, change):
    root = current(client, create(client))
    result = client.patch(f"/api/image-sets/{root['id']}", headers=headers(), json={
        "expected_row_version": root["row_version"], "draft": {**root["draft"], **change},
    })
    assert result.status_code == 422
    assert current(client, root) == root


def test_pre_patch_receipt_replays_with_legacy_normalized_hash(client):
    root = create(client)
    root["draft"] = legacy_draft()
    key = str(uuid4())
    with get_session_factory()() as session, session.begin():
        session.get(ImageSet, root["id"]).draft_json = legacy_draft()
        session.add(RequestIdempotency(
            actor_scope="shared_admin:image_sets", route_scope="image_sets:create", idempotency_key=key,
            payload_sha256=canonical_hash({"draft": legacy_draft(), "title": None}),
            response_status=201, response_json=root,
        ))
    replay = client.post("/api/image-sets", headers=headers(key), json={})
    assert replay.status_code == 201 and replay.json() == root
    assert client.post("/api/image-sets", headers=headers(key), json={"draft": {"market": "ID"}}).status_code == 409
    assert client.get("/api/image-sets").json()["total"] == 1
    assert current(client, root)["draft"]["market"] == "ID"
    with get_session_factory()() as session:
        assert "market" not in session.get(ImageSet, root["id"]).draft_json  # A read leaves old storage intact.
    saved = client.patch(f"/api/image-sets/{root['id']}", headers=headers(), json={
        "expected_row_version": root["row_version"], "draft": root["draft"], "title": "显式保存后补默认值",
    })
    assert saved.status_code == 200 and saved.json()["draft"]["market"] == "ID"
    with get_session_factory()() as session:
        assert session.get(ImageSet, root["id"]).draft_json["market"] == "ID"


def test_pre_patch_update_receipt_replays_before_stale_version_or_default_changes(client):
    root = create(client, draft={"market": "PH"})
    path = f"/api/image-sets/{root['id']}"
    legacy = legacy_draft()
    legacy["info"]["name"] = "原请求已保存内容"
    payload = {"draft": legacy, "title": None, "expected_row_version": 1}
    original_response = {**root, "draft": legacy, "row_version": 2, "draft_revision": 2}
    key = str(uuid4())
    with get_session_factory()() as session, session.begin():
        row = session.get(ImageSet, root["id"])
        row.row_version = 3  # A later edit must not prevent replay of the accepted historical response.
        session.add(RequestIdempotency(
            actor_scope="shared_admin:image_sets", route_scope=f"image_sets:{root['id']}:update", idempotency_key=key,
            payload_sha256=canonical_hash(payload), response_status=200, response_json=original_response,
        ))
    before = current(client, root)
    replay = client.patch(path, headers=headers(key), json=payload)
    assert replay.status_code == 200 and replay.json() == original_response
    explicit = {**payload, "draft": {**legacy, "market": "ID"}}
    assert client.patch(path, headers=headers(key), json=explicit).status_code == 409
    assert current(client, root) == before
    assert before["draft"]["market"] == "PH" and count_calls() == 0


@pytest.mark.parametrize("version", [None, 1, 2])
def test_plan_edit_preserves_explicit_version_and_emits_legacy_default(version):
    metadata = {} if version is None else {"native_prompt_version": version}
    previous = PlanDocument(language="zh", render_mode="native", **metadata)
    edited = apply_plan_edits(previous, PlanEdits.model_validate({"language": "zh", "items": [
        {"kind": "selling", "number": 1, "purpose": "用途", "copy": "标题", "prompt": "画面"},
    ]}))
    assert edited.native_prompt_version == (version or 1)
    assert edited.model_dump()["native_prompt_version"] == (version or 1)
    for mode in ("validation", "serialization"):
        schema = PlanDocument.model_json_schema(mode=mode)
        assert schema["additionalProperties"] is False
        assert schema["properties"]["native_prompt_version"]["enum"] == [1, 2]
    with pytest.raises(ValidationError):
        PlanDocument(language="zh", native_prompt_version=3)
    with pytest.raises(ValidationError):
        PlanDocument(language="zh", unknown="not allowed")


def test_planning_hash_retains_id_baseline_and_distinguishes_other_markets():
    baseline = ImageSetDraft()
    assert planning_input_hash(baseline, [], {}) == planning_input_hash(ImageSetDraft(market="ID"), [], {})
    hashes = {planning_input_hash(ImageSetDraft(market=market), [], {}) for market in ("ID", "MY", "PH")}
    assert len(hashes) == 3


@pytest.mark.parametrize("version,digest", [
    (1, "09aa8683591eaefe5a68e656b95fe927c24f26bb99d0e6e30c2ea25f77397d4f"),
    (2, "3bfb0222e7a1189a96b6ebe166dc81c9187cb146a0d0258233ac8d03919dcaf5"),
])
def test_native_compiler_matches_pinned_pre_patch_and_combined_outputs(version, digest):
    # Golden output from 020912c (v1) and a7ef40b (v2), covering all kinds/languages and revisions.
    prompts = [native_prompt(kind=kind, language=language, revision=revision, version=version,
                             copy="标题\nLabel", prompt="Original evidence only", style_brief="clean")
               for kind, language, revision in product(
                   ("selling", "scene", "white", "detail"), ("zh", "ms", "id", "fil"), (False, True),
               )]
    assert sha256("\0".join(prompts).encode()).hexdigest() == digest
    with pytest.raises(BusinessValidationError):
        native_prompt(kind="selling", language="zh", copy="", prompt="", style_brief="", version=3)


def selected_version(client, root, version):
    selected = plan(client, root)["version"]
    with get_session_factory()() as session, session.begin():
        row = session.get(ImageSetPlanVersion, selected["id"])
        row.document_json = {**row.document_json, "native_prompt_version": version}
    return selected["id"]


def operation_inputs(operation_id):
    with get_session_factory()() as session:
        return deepcopy(session.get(ExecutionOperation, operation_id).input_snapshot_json)


def assert_compiled(inputs, version, *, revision=False):
    assert inputs["native_prompt_version"] == version
    assert inputs["base_prompt"] == native_prompt(
        kind=inputs["kind"], language=inputs["language"], copy=inputs["copy"], prompt=inputs["user_prompt"],
        style_brief=inputs["style_brief"], revision=revision, version=version,
    )


@pytest.mark.parametrize("version", [1, 2])
def test_versioned_plan_read_edit_initial_pending_and_two_revision_generations(client, native_ready, version):
    root = native_ready
    original_id = selected_version(client, root, version)
    before = plan(client, root)["version"]
    assert before["document"]["native_prompt_version"] == version
    assert client.get(f"/api/image-sets/{root['id']}/plans/{original_id}").json() == before
    assert next(row for row in history(client, root) if row["id"] == original_id) == before
    edited = save(client, root, [edit_entry(before["document"]["items"][0], copy="修改标题")])
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"]["document"]["native_prompt_version"] == version
    assert count_calls() == 1
    root = current(client, root)
    accepted = start(client, root, position_key="selling-1")
    assert accepted.status_code == 202, accepted.text
    generation = accepted.json()
    initial, pending = generation["items"]
    assert_compiled(operation_inputs(initial["operation"]["id"]), version)
    finish_image(initial["operation"]["id"])
    path = slot_path(root, generation, pending)
    changed = client.patch(path, headers=headers(), json={
        "expected_item_version": pending["row_version"], "copy": "待确认详情", "prompt": "独立细节画面",
    })
    assert changed.status_code == 200, changed.text
    pending = changed.json()["items"][1]
    accepted = client.post(path + "/confirm", headers=headers(), json={"expected_item_version": pending["row_version"]})
    assert accepted.status_code == 202, accepted.text
    pending_operation = accepted.json()["items"][1]["operation"]["id"]
    assert_compiled(operation_inputs(pending_operation), version)
    finish_image(pending_operation)
    source = round_detail(client, root, generation)["items"][0]["composite"]
    for index in range(2):
        prefix, draft = revision(client, root, source, prompt=f"第{index + 1}次修订")
        accepted = confirm(client, prefix, draft)
        assert accepted.status_code == 202, accepted.text
        operation_id = accepted.json()["operation_id"]
        assert_compiled(operation_inputs(operation_id), version, revision=True)
        finish_image(operation_id)
        source = round_detail(client, root, generation)["items"][0]["composite"]
    assert count_calls() == 5  # Planning + two initial images + two explicit revisions, all mock.
    assert client.get(f"/api/image-sets/{root['id']}/plans/{original_id}").json() == before


def test_accepted_native_operation_uses_frozen_prompt_without_recompilation(client, native_ready, monkeypatch):
    root = native_ready
    selected_version(client, root, 2)
    accepted = start(client, root, position_key="selling-1")
    assert accepted.status_code == 202, accepted.text
    generation = accepted.json()
    operation_id = generation["items"][0]["operation"]["id"]
    frozen = operation_inputs(operation_id)

    def forbidden_compilation(**kwargs):
        raise AssertionError("An accepted operation must use its frozen prompt")

    for module in ("generation", "generation_slots", "image_revisions"):
        monkeypatch.setattr(f"productflow_backend.application.image_sets.{module}.native_prompt", forbidden_compilation)
    finish_image(operation_id)
    finish_image(operation_id)
    result = round_detail(client, root, generation)["items"][0]
    assert result["operation"]["state"] == "succeeded" and result["composite"] is not None
    assert operation_inputs(operation_id) == frozen
    assert count_calls() == 2


@pytest.mark.parametrize("accepted_version,expected_native", [(5, 1), (6, 2)])
def test_materialization_honors_accepted_planning_version(client, monkeypatch, accepted_version, expected_native):
    from productflow_backend.presentation.routes import image_set_plans

    prepare = image_set_plans.prepare_planning

    def accepted_prepare(*args, **kwargs):
        snapshot = prepare(*args, **kwargs)
        assert snapshot["planning_prompt_version"] == 7
        snapshot["planning_prompt_version"] = accepted_version
        if accepted_version == 5:
            snapshot["planning_prompt_version"] = 5
            snapshot.pop("creative_context")
            snapshot["draft"].pop("market")
            snapshot["existing_plan"].pop("native_prompt_version")
        return snapshot

    monkeypatch.setattr(image_set_plans, "prepare_planning", accepted_prepare)
    root = ready(client)
    response = submit(client, root)
    assert response.status_code == 202, response.text
    operation_id = response.json()["operation_id"]
    frozen = operation_inputs(operation_id)
    assert frozen["planning_prompt_version"] == accepted_version
    run_model(operation_id)
    run_local(operation_id)
    candidate = next(row for row in history(client, root) if row["operation_id"] == operation_id)
    assert candidate["document"].get("native_prompt_version") == expected_native
    assert choose(client, current(client, root), candidate["id"]).status_code == 200
    assert plan(client, root)["version"]["document"].get("native_prompt_version") == expected_native
    assert operation_inputs(operation_id) == frozen
    assert count_calls() == 1
