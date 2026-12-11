from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select
from test_image_sets import create, headers, png, upload

from productflow_backend.config import get_settings
from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation, ModelCall
from productflow_backend.infrastructure.db.image_set_models import ImageSet
from productflow_backend.infrastructure.db.image_set_workflow_models import ImageSetSlotDraft, ImageSetSlotPromptVersion
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.presentation.api import create_app


@pytest.fixture()
def client(configured_env, monkeypatch):
    monkeypatch.setenv("IMAGE_SET_REFERENCE_WORKFLOW_ENABLED", "true")
    get_settings.cache_clear()
    with TestClient(create_app()) as value:
        response = value.post("/api/auth/verified-session", json={"admin_key": "super-secret-access-key"})
        assert response.status_code == 200
        yield value
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ModelCall)) == 0
        assert session.scalar(select(func.count()).select_from(ExecutionOperation)) == 0


def wh(client, key=None):
    environment = client.get("/api/image-sets/requests/context").json()["environment"]
    return {**headers(key), "X-Image-Set-Environment": environment}


def ready(client):
    result = upload(client, create(client))
    assert result.status_code == 200, result.text
    return result.json()


def context(client, root, **kwargs):
    response = client.post(f"/api/image-sets/{root['id']}/workflow-contexts", headers=kwargs.pop("headers", wh(client)),
                           json={"expected_row_version": root["row_version"]}, **kwargs)
    assert response.status_code == 201, response.text
    return response.json()


def draft_url(root, ctx, index=0):
    item = ctx["snapshot"]["items"][index]["item_id"]
    return f"/api/image-sets/{root['id']}/workflow-contexts/{ctx['id']}/items/{item}/draft"


def ref(client, root, content=None, mime="image/png", **kwargs):
    return client.post(f"/api/image-sets/{root['id']}/reference-assets", headers=kwargs.pop("headers", wh(client)),
                       files={"image": ("target.png", content if content is not None else png(), mime)}, **kwargs)


def patch(client, url, draft, **changes):
    return client.patch(url, headers=wh(client), json={"expected_draft_id": draft["id"],
                        "expected_row_version": draft["row_version"], **changes})


def test_context_saved_snapshot_reuse_new_inputs_and_stable_slots(client):
    root = ready(client)
    ctx = context(client, root)
    assert context(client, root) == ctx
    assert client.get(f"/api/image-sets/{root['id']}/workflow-contexts").json() == [
        {key: value for key, value in ctx.items() if key != "accepted_root_version"}]
    url = draft_url(root, ctx)
    old = client.get(url).json()
    assert old["copy"] == "" and old["row_version"] == 1
    draft = root["draft"] | {"language": "ms", "product_info_text": "已保存的新商品资料"}
    updated = client.patch(f"/api/image-sets/{root['id']}", headers=headers(),
                           json={"expected_row_version": root["row_version"], "draft": draft}).json()
    new = context(client, updated)
    assert new["id"] != ctx["id"] and new["snapshot"]["language"] == "ms"
    assert new["snapshot"]["items"] == ctx["snapshot"]["items"]
    assert new["snapshot"]["product_assets"][0]["asset_id"] == root["assets"][0]["id"]
    assert patch(client, url, old, copy="旧稿本地输入").status_code == 409
    assert client.get(url).json() == old


def test_context_reuse_ignores_title_version_and_retains_saved_slots(client):
    root = ready(client)
    ctx = context(client, root)
    url = draft_url(root, ctx)
    saved = patch(client, url, client.get(url).json(), copy="原稿文字", visual_prompt="保留原稿画面").json()
    renamed = client.patch(f"/api/image-sets/{root['id']}", headers=headers(), json={
        "expected_row_version": root["row_version"], "draft": root["draft"], "title": "仅更改标题",
    }).json()
    assert renamed["draft_revision"] == root["draft_revision"]
    key = wh(client)
    receipt = {**ctx, "accepted_root_version": renamed["row_version"]}
    assert receipt["snapshot"]["source_root_version"] == root["row_version"]
    assert context(client, renamed, headers=key) == receipt
    assert context(client, renamed, headers=key) == receipt
    assert context(client, renamed) == receipt
    assert client.get(url).json() == saved
    assert client.get(f"/api/image-sets/{root['id']}/workflow-contexts").json() == [
        {key: value for key, value in ctx.items() if key != "accepted_root_version"}]


def test_slot_save_cas_verbatim_independence_and_reference_invalidation(client):
    root = ready(client)
    ctx = context(client, root)
    url, other_url = draft_url(root, ctx), draft_url(root, ctx, 1)
    original, other = client.get(url).json(), client.get(other_url).json()
    first_ref = ref(client, root).json()
    content = "  未通过生成校验的草稿\n" * 3000
    saved = patch(client, url, original, reference_asset_id=first_ref["id"], copy=content, visual_prompt=" ")
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["copy"] == content and saved["visual_prompt"] == " "
    assert saved["row_version"] == 2 and saved["selected_prompt_version_id"]
    assert client.get(other_url).json() == other
    assert patch(client, url, original, copy="不能覆盖").status_code == 409
    assert patch(client, url, saved | {"id": str(uuid4())}, copy="不能覆盖").status_code == 409
    assert patch(client, url, saved, copy=None).status_code == 422
    # Confirmation is S5; seed its valid persisted state to verify S2 invalidation.
    with get_session_factory()() as session:
        row = session.get(ImageSetSlotDraft, saved["id"])
        row.confirmed_prompt_version_id = row.selected_prompt_version_id
        row.row_version += 1
        session.commit()
    confirmed = client.get(url).json()
    second_ref = ref(client, root, png(48, 64)).json()
    replaced = patch(client, url, confirmed, reference_asset_id=second_ref["id"])
    assert replaced.status_code == 200, replaced.text
    replaced = replaced.json()
    assert replaced["confirmed_prompt_version_id"] is None and replaced["selected_prompt_version_id"] is None
    assert replaced["copy"] == content and client.get(first_ref["content_url"]).status_code == 200
    with get_session_factory()() as session:
        assert session.get(ImageSetSlotPromptVersion, saved["selected_prompt_version_id"]).copy_text == content
    assert patch(client, other_url, other, reference_asset_id=second_ref["id"], copy="另一槽").status_code == 200
    cleared = patch(client, url, replaced, reference_asset_id=None, copy="", visual_prompt="").json()
    assert cleared["reference_asset_id"] is None and cleared["copy"] == ""
    assert patch(client, url, cleared, copy="").json() == cleared
    assert len(client.get(f"/api/image-sets/{root['id']}").json()["assets"]) == 1


def test_upload_normalization_alpha_exif_and_bad_bytes(client):
    root = ready(client)
    image = Image.new("RGBA", (32, 48), (255, 0, 0, 80))
    stream = BytesIO()
    image.save(stream, format="PNG")
    result = ref(client, root, stream.getvalue())
    assert result.status_code == 201, result.text
    result = result.json()
    assert result["original_sha256"] == sha256(stream.getvalue()).hexdigest()
    response = client.get(result["content_url"])
    assert response.headers["cache-control"] == "private, no-store"
    assert result["sha256"] == sha256(response.content).hexdigest()
    with Image.open(BytesIO(response.content)) as preview:
        assert preview.mode == "RGBA" and preview.getpixel((0, 0))[3] == 80
    stream = BytesIO()
    image = image.convert("RGB")
    exif = image.getexif()
    exif[274] = 6
    image.save(stream, format="JPEG", exif=exif)
    rotated = ref(client, root, stream.getvalue(), "image/jpeg").json()
    assert (rotated["width"], rotated["height"]) == (48, 32)
    for content, mime in [(b"", "image/png"), (b"not an image", "image/png"), (png(), "image/jpeg")]:
        assert ref(client, root, content, mime).status_code == 400
    image.save(stream := BytesIO(), format="WEBP", save_all=True,
               append_images=[Image.new("RGB", image.size, "blue")])
    assert ref(client, root, stream.getvalue(), "image/webp").status_code == 400
    assert ref(client, root, png(), "application/octet-stream").status_code == 415
    assert not {"storage_path", "original_path", "normalized_path"} & result.keys()


def test_upload_receipt_replay_resolution_and_disabled_reads(client, monkeypatch):
    root = ready(client)
    ctx = context(client, root)
    key = wh(client)
    response = ref(client, root, headers=key)
    assert response.status_code == 201, response.text
    assert ref(client, root, headers=key).json() == response.json()
    assert ref(client, root, png(64, 64), headers=key).status_code == 409
    payload = {"image": {"filename": "target.png", "mime_type": "image/png", "byte_size": len(png()),
                         "sha256": sha256(png()).hexdigest()}}
    route = f"image_sets:{root['id']}:reference-assets"
    monkeypatch.setenv("IMAGE_SET_REFERENCE_WORKFLOW_ENABLED", "false")
    monkeypatch.setenv("UPLOAD_MAX_IMAGE_BYTES", "10")
    get_settings.cache_clear()
    assert ref(client, root, headers=key).json() == response.json()
    assert ref(client, root).status_code == 403
    resolved = client.post(f"/api/image-sets/requests/{key['Idempotency-Key']}/resolve", json={
        "route": route, "payload_sha256": canonical_hash(payload), "environment": key["X-Image-Set-Environment"],
    })
    assert resolved.status_code == 200 and resolved.json()["response"] == response.json()
    assert client.get(response.json()["content_url"]).status_code == 200
    assert client.get(draft_url(root, ctx)).status_code == 200
    assert client.get("/api/image-sets/workflow-capabilities").json()["reference_guided_enabled"] is False


def test_scope_environment_archive_and_closed_intent(client):
    root, other = ready(client), ready(client)
    ctx, other_ctx = context(client, root), context(client, other)
    url = draft_url(root, ctx)
    draft = client.get(url).json()
    other_ref = ref(client, other).json()
    assert patch(client, url, draft, reference_asset_id=other_ref["id"]).status_code == 404
    assert client.get(other_ref["content_url"].replace(other["id"], root["id"])).status_code == 404
    assert client.get(draft_url(root, other_ctx)).status_code == 404
    payload = {"expected_draft_id": draft["id"], "expected_row_version": 1, "copy": "保存"}
    assert client.patch(url, json=payload, headers=headers()).status_code == 422
    assert client.patch(url, json=payload, headers=headers() | {"X-Image-Set-Environment": "other"}).status_code == 409
    key = wh(client)
    route = f"image_sets:{root['id']}:workflow:{ctx['id']}:{draft['item_id']}:save"
    resolved = client.post(f"/api/image-sets/requests/{key['Idempotency-Key']}/resolve", json={
        "route": route, "payload_sha256": canonical_hash(payload), "environment": key["X-Image-Set-Environment"],
    })
    assert resolved.json()["status"] == "closed"
    assert client.patch(url, json=payload, headers=key).status_code == 409
    assert client.get(url).json() == draft
    for invalid in [route.replace(":save", ":analyze"), route.replace(ctx["id"], "invalid")]:
        assert client.get(f"/api/image-sets/requests/{uuid4()}", params={"route": invalid}).status_code == 422
    from productflow_backend.infrastructure.db.base import utcnow
    with get_session_factory()() as session:
        session.get(ImageSet, root["id"]).archived_at = utcnow()
        session.commit()
    assert patch(client, url, draft, copy="归档禁止保存").status_code == 409
    assert ref(client, root).status_code == 409
    assert client.get(url).status_code == 200
    client.delete("/api/auth/session")
    assert client.get(other_ref["content_url"]).status_code == 401
    assert client.get(url).status_code == 401


def test_upload_limits_do_not_change_product_original_policy(client, monkeypatch):
    root = ready(client)
    monkeypatch.setenv("UPLOAD_MAX_IMAGE_BYTES", "10")
    get_settings.cache_clear()
    assert ref(client, root).status_code == 413
    assert upload(client, root).status_code == 200
    monkeypatch.setenv("UPLOAD_MAX_IMAGE_BYTES", "1000000")
    monkeypatch.setenv("UPLOAD_MAX_PIXELS", "100")
    get_settings.cache_clear()
    assert ref(client, root).status_code == 400


def test_provider_input_limits_without_model_credentials(client):
    from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
    root = ready(client)
    with get_session_factory()() as session:
        profile = ProviderProfile(name="isolated input limits", api_key=None,
                                  config_json={"image_input_max_bytes": 50})
        session.add(profile)
        session.flush()
        binding = session.scalar(select(ProviderBinding).where(ProviderBinding.purpose == "text"))
        binding.provider_profile_id = profile.id
        session.commit()
    capabilities = client.get("/api/image-sets/workflow-capabilities")
    assert capabilities.status_code == 200
    assert capabilities.json()["reference_upload_max_bytes"] == 50
    assert capabilities.json()["reference_processed_max_bytes"] == 50
    assert "api_key" not in capabilities.text
    assert ref(client, root).status_code == 413


def test_context_requires_saved_evidence_and_current_root_version(client):
    root = create(client)
    url = f"/api/image-sets/{root['id']}/workflow-contexts"
    assert client.post(url, headers=wh(client), json={"expected_row_version": 1}).status_code == 400
    root = upload(client, root).json()
    assert client.post(url, headers=wh(client), json={"expected_row_version": 1}).status_code == 409
    assert client.post(url, headers=wh(client), json={"expected_row_version": True}).status_code == 422
    assert client.post(url, headers=wh(client), json={"expected_row_version": root["row_version"],
                                                   "unsaved_inputs": "不能偷偷冻结"}).status_code == 422


def test_patch_receipt_survives_disable_and_file_paths_are_not_an_upload(client, monkeypatch):
    root = ready(client)
    ctx = context(client, root)
    url = draft_url(root, ctx)
    draft = client.get(url).json()
    key = wh(client)
    payload = {"expected_draft_id": draft["id"], "expected_row_version": 1, "copy": "保存后响应丢失"}
    response = client.patch(url, headers=key, json=payload)
    assert response.status_code == 200
    assert client.post(f"/api/image-sets/{root['id']}/reference-assets", headers=wh(client),
                       json={"path": "Z:\\private.png"}).status_code == 422
    monkeypatch.setenv("IMAGE_SET_REFERENCE_WORKFLOW_ENABLED", "false")
    get_settings.cache_clear()
    assert client.patch(url, headers=key, json=payload).json() == response.json()
    assert patch(client, url, response.json(), copy="新稿").status_code == 403
    assert client.get(url).json() == response.json()
