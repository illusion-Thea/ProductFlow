"""Per-slot acceptance, CAS and immutable evidence on PostgreSQL with Redis delivery."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from test_image_set_generation import key, prepared
from test_image_set_postgres import image_set_client as image_set_client
from test_image_set_postgres import wait_until

from productflow_backend.domain.model_execution import canonical_hash
from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.image_set_generation_models import ImageSetGenerationItem
from productflow_backend.infrastructure.db.session import get_session_factory


def test_pending_slot_pg_cas_and_redis_only_dispatches_confirmed_position(image_set_client):
    client = image_set_client
    root_id, payload = prepared(client)
    response = client.post(f"/api/image-sets/{root_id}/generations", headers=key(),
                           json={**payload, "position_key": "selling-1"})
    assert response.status_code == 202, response.text
    generation = response.json()
    first, second = generation["items"]
    path = f"/api/image-sets/{root_id}/generations/{generation['id']}"
    completed = wait_until(lambda: (row if (row := client.get(path).json())["items"][0]["composite"] else None))
    assert completed["state"] == "active" and completed["items"][1]["operation"] is None
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(ExecutionOperation).where(
            ExecutionOperation.image_set_generation_id == generation["id"],
        )) == 1
        original = deepcopy(session.get(ImageSetGenerationItem, second["id"]).snapshot_json)
    tampered = deepcopy(original)
    tampered["assets"] = []
    with pytest.raises(IntegrityError, match="image_set_generation_item_immutable"):
        with get_session_factory()() as session, session.begin():
            session.execute(update(ImageSetGenerationItem).where(ImageSetGenerationItem.id == second["id"]).values(
                snapshot_json=tampered, input_hash=canonical_hash(tampered), row_version=2,
            ))
    barrier = Barrier(2)

    def save(prompt):
        barrier.wait(timeout=5)
        return client.patch(path + f"/items/{second['id']}", headers=key(), json={
            "expected_item_version": 1, "copy": "", "prompt": prompt,
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["原图白底一", "原图白底二"]))
    assert sorted(result.status_code for result in results) == [200, 409]
    saved = next(result.json() for result in results if result.status_code == 200)
    assert saved["items"][1]["row_version"] == 2
    confirm = path + f"/items/{second['id']}/confirm"
    receipt = key()
    accepted = client.post(confirm, headers=receipt, json={"expected_item_version": 2})
    assert accepted.status_code == 202, accepted.text
    assert client.post(confirm, headers=receipt, json={"expected_item_version": 2}).json() == accepted.json()
    assert client.patch(path + f"/items/{second['id']}", headers=key(), json={
        "expected_item_version": 2, "copy": "changed", "prompt": "changed",
    }).status_code == 409
    with pytest.raises(IntegrityError, match="image_set_generation_item_immutable"):
        with get_session_factory()() as session, session.begin():
            session.execute(update(ImageSetGenerationItem).where(ImageSetGenerationItem.id == first["id"]).values(
                latest_operation_id=None,
            ))
    wait_until(lambda: client.get(path).json()["state"] == "finished")
    with get_session_factory()() as session:
        operations = list(session.scalars(select(ExecutionOperation).where(
            ExecutionOperation.image_set_generation_id == generation["id"],
        )))
        assert len(operations) == 2
        assert all(op.input_snapshot_json["assets"] == original["assets"] for op in operations)
