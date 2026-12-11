"""Real PostgreSQL/app-role concurrency; exclusively the registered, stopped mock environment."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select, text

from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation, ModelCall
from productflow_backend.infrastructure.db.image_set_workflow_models import (
    ImageSetReferenceAsset,
    ImageSetSlotPromptVersion,
)
from productflow_backend.infrastructure.db.session import get_engine, get_session_factory
from productflow_backend.presentation.api import create_app


@pytest.fixture(scope="module")
def client():
    if not os.environ.get("PF_WORKFLOW_PERSISTENCE_EVIDENCE"):
        pytest.skip("Requires registered mock environment runner")
    contract = json.loads(Path(os.environ["PF_RUNTIME_CONTRACT"]).read_text())
    assert contract["mock_only"] and contract["role"] == "check"
    assert get_engine().url.database == contract["database"]["name"]
    assert get_engine().url.username == contract["database"]["app"]
    with get_engine().connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261211_0047"
    with get_session_factory()() as session:
        before = [session.scalar(select(func.count()).select_from(model)) for model in (ModelCall, ExecutionOperation)]
    with TestClient(create_app()) as value:
        assert (
            value.post("/api/auth/verified-session", json={"admin_key": get_settings().admin_access_key}).status_code
            == 200
        )
        yield value
    with get_session_factory()() as session:
        after = [session.scalar(select(func.count()).select_from(model)) for model in (ModelCall, ExecutionOperation)]
        assert after == before, "Persistence must not create execution or model-call records"


def headers(client, key=None):
    environment = client.get("/api/image-sets/requests/context").json()["environment"]
    return {"Idempotency-Key": key or str(uuid4()), "X-Image-Set-Environment": environment}


def png():
    stream = BytesIO()
    Image.new("RGBA", (40, 60), (200, 10, 0, 100)).save(stream, format="PNG")
    return stream.getvalue()


def root(client):
    response = client.post("/api/image-sets", headers=headers(client), json={"title": "S2 isolated PG evidence"})
    assert response.status_code == 201, response.text
    row = response.json()
    response = client.post(
        f"/api/image-sets/{row['id']}/assets",
        headers=headers(client),
        data={"expected_row_version": row["row_version"]},
        files={"images": ("original.png", png(), "image/png")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def concurrent(actions):
    barrier = Barrier(len(actions))

    def run(action):
        barrier.wait(timeout=10)
        return action()

    with ThreadPoolExecutor(max_workers=len(actions)) as pool:
        return list(pool.map(run, actions))


def context(client, row):
    response = client.post(
        f"/api/image-sets/{row['id']}/workflow-contexts",
        headers=headers(client),
        json={"expected_row_version": row["row_version"]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_context_concurrent_creation_reuses_identity(client):
    row = root(client)
    results = concurrent([lambda: context(client, row) for _ in range(3)])
    assert results[0] == results[1] == results[2]
    assert len(client.get(f"/api/image-sets/{row['id']}/workflow-contexts").json()) == 1
    renamed = client.patch(f"/api/image-sets/{row['id']}", headers=headers(client), json={
        "expected_row_version": row["row_version"], "draft": row["draft"], "title": "改名保留原稿",
    })
    assert renamed.status_code == 200, renamed.text
    reused = concurrent([lambda: context(client, renamed.json()) for _ in range(3)])
    assert reused[0] == reused[1] == reused[2] == {
        **results[0], "accepted_root_version": renamed.json()["row_version"],
    }
    assert len(client.get(f"/api/image-sets/{row['id']}/workflow-contexts").json()) == 1


def test_upload_same_intent_and_distinct_slot_cas(client):
    row = root(client)
    ctx = context(client, row)
    upload_headers = headers(client)

    def upload():
        return client.post(
            f"/api/image-sets/{row['id']}/reference-assets",
            headers=upload_headers,
            files={"image": ("target.png", png(), "image/png")},
        )

    responses = concurrent([upload, upload])
    assert [r.status_code for r in responses] == [201, 201], [r.text for r in responses]
    assert responses[0].json() == responses[1].json()
    reference = responses[0].json()
    with get_session_factory()() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ImageSetReferenceAsset)
                .where(ImageSetReferenceAsset.image_set_id == row["id"])
            )
            == 1
        )
    urls = [
        f"/api/image-sets/{row['id']}/workflow-contexts/{ctx['id']}/items/{i['item_id']}/draft"
        for i in ctx["snapshot"]["items"][:2]
    ]
    drafts = [client.get(url).json() for url in urls]

    def save(index, copy, version=1):
        return client.patch(
            urls[index],
            headers=headers(client),
            json={
                "expected_draft_id": drafts[index]["id"],
                "expected_row_version": version,
                "reference_asset_id": reference["id"],
                "copy": copy,
            },
        )

    results = concurrent([lambda: save(0, "same slot A"), lambda: save(0, "same slot B")])
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    results = concurrent([lambda: save(0, "独立槽一", 2), lambda: save(1, "独立槽二")])
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    for response in results:
        saved = response.json()
        with get_session_factory()() as session:
            version = session.get(ImageSetSlotPromptVersion, saved["selected_prompt_version_id"])
            assert version.copy_text == saved["copy"] and version.reference_asset_id == reference["id"]
    assert client.get(reference["content_url"]).status_code == 200


def test_lost_save_receipt_and_reference_replacement_preserve_versions(client):
    row = root(client)
    ctx = context(client, row)
    item = ctx["snapshot"]["items"][0]["item_id"]
    url = f"/api/image-sets/{row['id']}/workflow-contexts/{ctx['id']}/items/{item}/draft"
    draft = client.get(url).json()
    key = headers(client)
    payload = {"expected_draft_id": draft["id"], "expected_row_version": 1, "copy": "原始文案", "visual_prompt": " "}
    first = client.patch(url, headers=key, json=payload)
    assert first.status_code == 200, first.text
    assert client.patch(url, headers=key, json=payload).json() == first.json()
    from productflow_backend.domain.model_execution import canonical_hash

    response = client.post(
        f"/api/image-sets/requests/{key['Idempotency-Key']}/resolve",
        json={
            "route": f"image_sets:{row['id']}:workflow:{ctx['id']}:{item}:save",
            "payload_sha256": canonical_hash(payload),
            "environment": key["X-Image-Set-Environment"],
        },
    )
    assert response.status_code == 200 and response.json()["response"] == first.json()
    uploaded = client.post(
        f"/api/image-sets/{row['id']}/reference-assets",
        headers=headers(client),
        files={"image": ("target.png", png(), "image/png")},
    ).json()
    changed = client.patch(
        url,
        headers=headers(client),
        json={"expected_draft_id": draft["id"], "expected_row_version": 2, "reference_asset_id": uploaded["id"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["selected_prompt_version_id"] is None
    with get_session_factory()() as session:
        assert (
            session.get(ImageSetSlotPromptVersion, first.json()["selected_prompt_version_id"]).copy_text == "原始文案"
        )


def test_reference_replacement_save_reuse_and_confirmation_are_atomic(client):
    row = root(client)
    ctx = context(client, row)
    item = ctx["snapshot"]["items"][0]["item_id"]
    base = f"/api/image-sets/{row['id']}/workflow-contexts/{ctx['id']}/items/{item}"
    url = f"{base}/draft"

    def save(draft, **changes):
        return client.patch(url, headers=headers(client), json={"expected_draft_id": draft["id"],
            "expected_row_version": draft["row_version"], **changes})

    references = [client.post(f"/api/image-sets/{row['id']}/reference-assets", headers=headers(client),
        files={"image": ("target.png", png(), "image/png")}).json() for _ in range(2)]
    first = save(client.get(url).json(), reference_asset_id=references[0]["id"],
                 copy="", visual_prompt="商品居中完整展示，无宣传文字。")
    assert first.status_code == 200, first.text
    original = first.json()
    replaced = save(original, reference_asset_id=references[1]["id"])
    assert replaced.status_code == 200, replaced.text
    draft = replaced.json()
    results = concurrent([
        lambda: save(draft, copy=draft["copy"], visual_prompt=draft["visual_prompt"]) for _ in range(2)])
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    saved = next(r.json() for r in results if r.status_code == 200)
    assert saved["row_version"] == draft["row_version"] + 1
    assert saved["selected_prompt_version_id"] != original["selected_prompt_version_id"]
    unchanged = concurrent([
        lambda: save(saved, copy=saved["copy"], visual_prompt=saved["visual_prompt"]) for _ in range(2)])
    assert all(r.status_code == 200 and r.json() == saved for r in unchanged)
    confirmed = client.post(f"{base}/plan-confirmations", headers=headers(client), json={
        "expected_draft_id": saved["id"], "expected_row_version": saved["row_version"],
        "expected_input_sha256": saved["input_sha256"], "prompt_version_id": saved["selected_prompt_version_id"],
        "acknowledge_warnings": True,
    })
    assert confirmed.status_code == 200, confirmed.text
    assert save(confirmed.json(), copy=saved["copy"], visual_prompt=saved["visual_prompt"]).json() == confirmed.json()
    reverted = save(confirmed.json(), reference_asset_id=references[0]["id"])
    assert reverted.status_code == 200, reverted.text
    reused = save(reverted.json(), copy=saved["copy"], visual_prompt=saved["visual_prompt"])
    assert reused.status_code == 200, reused.text
    assert reused.json()["selected_prompt_version_id"] == original["selected_prompt_version_id"]
    with get_session_factory()() as session:
        versions = list(session.scalars(select(ImageSetSlotPromptVersion).where(
            ImageSetSlotPromptVersion.slot_draft_id == saved["id"])))
        assert len(versions) == 2
        assert all(version.visual_prompt == saved["visual_prompt"] for version in versions)
