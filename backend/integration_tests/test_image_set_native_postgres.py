"""Native planning and per-position results through real PostgreSQL and Redis, with mock transport."""
from __future__ import annotations

import hashlib
import io
from uuid import uuid4

from PIL import Image
from test_image_set_postgres import image_set_client as image_set_client
from test_image_set_postgres import wait_until


def exercise_native_slots(client):
    def write(method, path, **kwargs):
        result = getattr(client, method)(path, headers={"Idempotency-Key": str(uuid4())}, **kwargs)
        assert result.status_code in {200, 201, 202}, result.text
        return result.json()

    root = write("post", "/api/image-sets", json={"draft": {
        "info": {"name": "原生成图逐图集成验收"}, "groups": {"main": True, "detail": True},
        "types": {kind: {"enabled": kind in {"selling", "detail"}, "count": 1}
                  for kind in ("selling", "white", "scene", "detail")},
    }})
    picture = io.BytesIO()
    Image.new("RGB", (160, 160), "#d9a9aa").save(picture, format="PNG")
    prefix = f"/api/image-sets/{root['id']}"
    root = write("post", prefix + "/assets", data={"expected_row_version": root["row_version"]},
                 files=[("images", ("synthetic.png", picture.getvalue(), "image/png"))])
    write("post", prefix + "/analyses", json={"expected_row_version": root["row_version"]})
    wait_until(lambda: client.get(prefix + "/status").json()["operation"]["state"] == "succeeded", seconds=60)
    root = client.get(prefix).json()
    planned = write("post", prefix + "/planning", json={"expected_row_version": root["row_version"]})
    wait_until(lambda: client.get(prefix + "/status").json()["operation"]["state"] == "succeeded", seconds=60)
    root = client.get(prefix).json()
    versions = client.get(prefix + "/plans/history", params={"language": "zh"}).json()
    version = next(row for row in versions if row["operation_id"] == planned["operation_id"])
    assert version["document"]["render_mode"] == "native" and version["document"]["style_brief"]
    selected = write("post", prefix + "/plan-selection", json={
        "expected_row_version": root["row_version"], "expected_plan_id": None,
        "selected_version_id": version["id"],
    })
    generation = write("post", prefix + "/generations", json={
        "expected_row_version": selected["row_version"], "plan_version_id": version["id"],
        "language": "zh", "position_key": "selling-1",
    })
    path = prefix + f"/generations/{generation['id']}"
    first = wait_until(lambda: (row if (row := client.get(path).json())["items"][0]["composite"] else None), seconds=60)
    assert first["state"] == "active" and first["items"][1]["operation"] is None
    pending = first["items"][1]
    item_path = path + f"/items/{pending['id']}"
    changed = write("patch", item_path, json={"expected_item_version": pending["row_version"],
                    "copy": "局部结构特写", "prompt": "放大原图可见结构，结合局部标注展示商品细节。"})
    assert changed["items"][1]["copy"] == "局部结构特写"
    key = {"Idempotency-Key": str(uuid4())}
    payload = {"expected_item_version": changed["items"][1]["row_version"]}
    accepted = client.post(item_path + "/confirm", headers=key, json=payload)
    assert accepted.status_code == 202, accepted.text
    assert client.post(item_path + "/confirm", headers=key, json=payload).json() == accepted.json()
    finished = wait_until(
        lambda: (row if (row := client.get(path).json())["state"] == "finished" else None), seconds=60,
    )
    assert len(finished["items"]) == 2
    for item in finished["items"]:
        composite = item["composite"]
        assert composite["render_mode"] == "native" and composite["layout"] is None
        preview = client.get(composite["preview_url"])
        assert preview.status_code == 200
        assert hashlib.sha256(preview.content).hexdigest() == composite["sha256"]
        assert client.get(composite["download_url"]).content == preview.content
    return {"root_id": root["id"], "generation": finished, "planning": version}


def test_native_pending_copy_and_complete_results_through_postgres_redis(image_set_client):
    from sqlalchemy import func, select

    from productflow_backend.infrastructure.db.composition_models import TextLayerVersion
    from productflow_backend.infrastructure.db.execution_models import (
        ExecutionAttempt,
        ExecutionOperation,
        ExecutionStage,
        ModelCall,
    )
    from productflow_backend.infrastructure.db.session import get_session_factory

    result = exercise_native_slots(image_set_client)
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(TextLayerVersion).where(
            TextLayerVersion.image_set_id == result["root_id"],
        )) == 0
        calls = select(func.count()).select_from(ModelCall).join(ExecutionStage).join(ExecutionAttempt)
        calls = calls.join(ExecutionOperation, ExecutionAttempt.operation_id == ExecutionOperation.id)
        calls = calls.where(ExecutionOperation.image_set_id == result["root_id"])
        assert session.scalar(calls) == 4
