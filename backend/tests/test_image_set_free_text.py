from __future__ import annotations

import pytest
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls, run_local, run_model, submit
from test_image_set_analysis import status as operation_status
from test_image_set_planning import complete, current, plan, update
from test_image_sets import create, headers, upload

from productflow_backend.application.image_sets.analysis import info_provenance
from productflow_backend.application.image_sets.plans import current_input_hash
from productflow_backend.domain.image_set_plans import active_plan_positions, planning_input_hash
from productflow_backend.domain.image_sets import (
    INFO_FIELDS,
    INFO_TITLES,
    ImageSetDraft,
    ProductAnalysis,
    legacy_info_text,
)
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.image_set_models import ImageSet, ImageSetAnalysis
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.text.image_set_analysis import ImageSetAnalysisTransport
from productflow_backend.presentation.schemas.image_sets import ImageSetAnalysisSubmitRequest


def test_legacy_text_adapter_preserves_order_content_and_explicit_empty():
    old = {"styling": "夜间\n室内", "name": "文胸", "audience": ""}
    text = "[产品名称]\n文胸\n\n[场景适配与穿搭方案]\n夜间\n室内"
    assert legacy_info_text(old) == text
    assert legacy_info_text({key: {"text": value} for key, value in old.items()}) == text
    draft = ImageSetDraft(info=old)
    assert draft.product_info_text == text and "info" not in draft.model_dump()
    assert ImageSetDraft(info=old, product_info_text="").product_info_text == ""


def test_analysis_submit_keeps_legacy_request_hash_and_explicit_empty():
    old = {"expected_row_version": 1, "acknowledge_possible_duplicate_charge": False}
    assert ImageSetAnalysisSubmitRequest(expected_row_version=1).idempotency_payload() == old
    assert ImageSetAnalysisSubmitRequest(expected_row_version=1, user_supplementary_input="").idempotency_payload() == {
        **old, "user_supplementary_input": "",
    }


def test_supplement_only_draft_changes_planning_hash():
    assert planning_input_hash(ImageSetDraft(user_supplementary_input="材质A"), [], {}) != planning_input_hash(
        ImageSetDraft(user_supplementary_input="材质B"), [], {},
    )


def test_direct_supplement_submission_is_atomic_idempotent_and_reanalysis_keeps_it(client):
    root = upload(client, create(client, draft={"product_info_text": "旧分析文本"})).json()
    key = headers()
    response = submit(client, root, headers=key, user_supplementary_input="莫代尔棉，不要强塑形")
    assert response.status_code == 202
    assert submit(client, root, headers=key, user_supplementary_input="莫代尔棉，不要强塑形").json() == response.json()
    assert submit(client, root, headers=key, user_supplementary_input="变化").status_code == 409
    accepted = current(client, root)
    assert accepted["draft_revision"] == root["draft_revision"] + 1
    assert accepted["draft"]["user_supplementary_input"] == "莫代尔棉，不要强塑形"
    assert accepted["draft"]["product_info_text"] == "旧分析文本"
    operation = response.json()["operation_id"]
    run_model(operation)
    run_local(operation)
    root = current(client, root)
    assert root["latest_analysis"]["user_supplementary_input"] == "莫代尔棉，不要强塑形"
    assert root["draft"]["product_info_text"] == root["latest_analysis"]["product_info_text"]
    second = submit(client, root).json()["operation_id"]
    run_model(second)
    run_local(second)
    assert current(client, root)["draft"]["user_supplementary_input"] == "莫代尔棉，不要强塑形"
    assert count_calls() == 2


def test_direct_supplement_validation_does_not_write_or_dispatch(client):
    root = upload(client, create(client, draft={"user_supplementary_input": "保留"})).json()
    root = current(client, root)
    assert submit(client, root, user_supplementary_input="长" * 16001).status_code == 400
    assert submit(client, root, user_supplementary_input=None).status_code == 422
    assert current(client, root) == root and count_calls() == 0


def test_stale_submission_cannot_clear_supplement_and_explicit_empty_can(client):
    root = upload(client, create(client, draft={"user_supplementary_input": "保留"})).json()
    newer = update(client, root, platform="Shopee")
    assert submit(client, root, user_supplementary_input="").status_code == 409
    assert current(client, root)["draft"]["user_supplementary_input"] == "保留"
    operation = submit(client, newer, user_supplementary_input="").json()["operation_id"]
    run_model(operation)
    run_local(operation)
    loaded = current(client, root)
    assert loaded["draft"]["user_supplementary_input"] == ""
    assert loaded["latest_analysis"]["user_supplementary_input"] == "" and count_calls() == 1


@pytest.mark.parametrize("supplement", ["", "莫代尔棉，主打杯顶单手开扣，不要强塑形，不要强调透气"])
def test_reanalysis_preserves_supplement_and_immutable_history(client, supplement):
    root = upload(client, create(client, draft={"user_supplementary_input": supplement})).json()
    for platform in ("Shopee", "Lazada"):
        root = update(client, root, platform=platform)
        operation = submit(client, root).json()["operation_id"]
        run_model(operation)
        run_local(operation)
        root = current(client, root)
        text = root["draft"]["product_info_text"]
        assert root["draft"]["user_supplementary_input"] == supplement
        assert all(f"[{title}]" in text for title in INFO_TITLES)
        assert supplement in text  # Mock copies the raw input; this is not a model-quality assertion.
        with get_session_factory()() as session:
            snapshot = session.get(ExecutionOperation, operation).input_snapshot_json
            assert snapshot["response_format"] == "text" and "response_schema" not in snapshot
            assert snapshot["user_supplementary_input"] == supplement and snapshot["platform"] == platform
            assert info_provenance(session, session.get(ImageSet, root["id"]))[
                "product_info_text"]["origin"] == "previous_analysis"
    history = client.get(f"/api/image-sets/{root['id']}/analyses").json()
    assert len(history) == 2 and all(row["user_supplementary_input"] == supplement for row in history)
    assert all(row["schema_version"] == 2 for row in history)
    update(client, root, product_info_text="手工自由段落", user_supplementary_input="新补充")
    assert client.get(f"/api/image-sets/{root['id']}/analyses").json() == history
    assert count_calls() == 2


def test_custom_paragraphs_roundtrip_planning_and_staleness(client):
    text = "[拍摄禁忌]\n不要强塑形\n\n没有固定标题的说明 🌿\n\n[自定义]\n只拍侧面"
    root = upload(client, create(client, draft={
        "product_info_text": text, "user_supplementary_input": "莫代尔棉",
    })).json()
    complete(client, root)
    root = current(client, root)
    assert root["draft"]["product_info_text"] == text
    assert not plan(client, root)["stale"]
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, plan(client, root)["version"]["operation_id"]).input_snapshot_json
        assert snapshot["product_info_text"] == text
        assert snapshot["user_supplementary_input"] == "莫代尔棉"
        assert "info" not in snapshot
    root = update(client, root, product_info_text="段落已删除，完全自由文本")
    assert plan(client, root)["stale"]
    complete(client, root)
    root = current(client, root)
    assert not plan(client, root)["stale"] and count_calls() == 2
    root = update(client, root, user_supplementary_input="不要展示背面")
    assert plan(client, root)["stale"] and count_calls() == 2


def test_old_storage_read_is_nonmutating_and_save_uses_text(client):
    root = create(client)
    with get_session_factory()() as session, session.begin():
        row = session.get(ImageSet, root["id"])
        old = {k: v for k, v in row.draft_json.items() if k not in {"product_info_text", "user_supplementary_input"}}
        old["info"] = {"name": "历史名称", "craft": "历史工艺"}
        row.draft_json = old
    loaded = current(client, root)
    assert loaded["draft"]["product_info_text"] == "[产品名称]\n历史名称\n\n[工艺细节精解]\n历史工艺"
    with get_session_factory()() as session:
        assert session.get(ImageSet, root["id"]).draft_json == old
    saved = update(client, loaded, product_info_text="[自定义]\n新文案")
    with get_session_factory()() as session:
        value = session.get(ImageSet, root["id"]).draft_json
        assert "info" not in value and value["product_info_text"] == "[自定义]\n新文案"
    complete(client, upload(client, saved).json())


def test_old_plan_input_hash_is_preserved_until_text_save(client):
    root = create(client)
    with get_session_factory()() as session, session.begin():
        row = session.get(ImageSet, root["id"])
        old = {k: v for k, v in row.draft_json.items() if k not in {"product_info_text", "user_supplementary_input"}}
        old["info"] = dict.fromkeys(INFO_FIELDS, "")
        old["info"]["name"] = "历史名称"
        row.draft_json = old
        provenance = {key: {"origin": "user_input", "analysis_id": None,
                            "previous_sources": [], "previous_unknowns": []} for key in INFO_FIELDS}
        expected = canonical_hash({
            "platform": old["platform"], "language": old["language"], "info": old["info"],
            "info_provenance": provenance, "assets": [], "positions": active_plan_positions(ImageSetDraft(**old)),
        })
        assert current_input_hash(session, row, "zh") == expected
    root = upload(client, current(client, root)).json()
    complete(client, root)
    assert not plan(client, current(client, root))["stale"]


def test_legacy_accepted_result_keeps_length_rule_and_history_evidence(client, monkeypatch):
    from productflow_backend.presentation.routes import image_sets

    prepare = image_sets.prepare_analysis

    def legacy_prepare(*args, **kwargs):
        snapshot = prepare(*args, **kwargs)
        for key in ("response_format", "product_info_text", "user_supplementary_input"):
            snapshot.pop(key)
        snapshot.update(schema_version=1, analysis_prompt_version=4, info_max_length=7,
                        response_schema=ProductAnalysis.model_json_schema(), info=dict.fromkeys(INFO_FIELDS, "旧"),
                        info_provenance={})
        return snapshot

    monkeypatch.setattr(image_sets, "prepare_analysis", legacy_prepare)
    root = upload(client, create(client)).json()
    operation = submit(client, root).json()["operation_id"]
    run_model(operation)
    run_local(operation)
    loaded = current(client, root)
    result = loaded["latest_analysis"]
    assert result["schema_version"] == 1 and result["user_supplementary_input"] == ""
    assert result["product_info_text"] == legacy_info_text(dict.fromkeys(INFO_FIELDS, "旧"))
    assert len(result["product_info_text"]) > 7
    assert loaded["draft"]["product_info_text"] == result["product_info_text"]
    detail = client.get(f"/api/image-sets/{root['id']}/analyses/{result['id']}").json()
    assert detail == client.get(f"/api/image-sets/{root['id']}/analyses").json()[0]
    with get_session_factory()() as session:
        saved = session.get(ImageSetAnalysis, result["id"])
        assert saved.result_json == result["result"] and "product_info_text" not in saved.result_json
        provenance = info_provenance(session, session.get(ImageSet, root["id"]))["product_info_text"]
        assert provenance["origin"] == "previous_analysis"
        assert provenance["legacy_section_evidence"]["craft"] == {
            key: result["result"]["craft"][key] for key in ("sources", "unknowns")
        }
    assert count_calls() == 1


@pytest.mark.parametrize("text", [
    "", "```text\n[产品名称]\n商品\n```", '{"product_info_text":"商品"}', '[{"name":"商品"}]',
])
def test_new_analysis_rejects_nontext_formats_without_overwriting_or_retrying(client, text):
    root = upload(client, create(client, draft={"product_info_text": "保留旧稿"})).json()
    operation = submit(client, root).json()["operation_id"]

    class InvalidFormat:
        def send(self, permit):
            return ImageSetAnalysisTransport.mock_response(permit, text)

    run_model(operation, InvalidFormat())
    run_local(operation)
    assert operation_status(client, root)["operation"]["state"] == "failed"
    assert current(client, root)["draft"]["product_info_text"] == "保留旧稿"
    assert client.get(f"/api/image-sets/{root['id']}/analyses").json() == [] and count_calls() == 1


@pytest.mark.parametrize("field", ["product_info_text", "user_supplementary_input"])
def test_text_limits_count_unicode_and_preserve_rejected_draft(client, field):
    root = create(client, draft={field: "🌿" * 16000})
    response = client.patch(f"/api/image-sets/{root['id']}", headers=headers(), json={
        "expected_row_version": root["row_version"], "draft": {**root["draft"], field: "🌿" * 16001},
    })
    assert response.status_code == 400
    assert current(client, root)["draft"][field] == "🌿" * 16000
