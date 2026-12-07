from __future__ import annotations

from uuid import uuid4

from test_composition_rendering import render_input as render_input
from test_image_set_analysis import client as client
from test_image_set_analysis import count_calls
from test_image_set_generation import finish_image, round_detail, start
from test_image_set_generation import generation_ready as generation_ready
from test_image_set_image_revisions import confirm, edit_locally, revision
from test_image_set_planning import current
from test_image_sets import headers


def feedback(client, root, composite, value, version=0, **kwargs):
    return client.put(f"/api/image-sets/{root['id']}/composites/{composite['id']}/feedback",
                      headers=kwargs.pop("headers", headers()), json={
                          "expected_feedback_version": version, "feedback": value, **kwargs,
                      })


def choose(client, root, generation, position, composite_id, version=0, **kwargs):
    return client.put(
        f"/api/image-sets/{root['id']}/generations/{generation['id']}/items/{position['id']}/selection",
        headers=kwargs.pop("headers", headers()), json={
            "expected_selection_version": version, "composite_id": composite_id, **kwargs,
        },
    )


def completed(client, root):
    response = start(client, root)
    assert response.status_code == 202, response.text
    generation = response.json()
    for position in generation["items"]:
        finish_image(position["operation"]["id"])
    return round_detail(client, root, generation)


def test_feedback_selection_cas_receipts_and_revocation_are_separate_from_generation(client, generation_ready):
    root = generation_ready
    generation = completed(client, root)
    item = generation["items"][0]
    composite = item["composite"]
    calls = count_calls()
    assert composite["feedback"] == "undecided" and composite["feedback_version"] == 0
    assert item["current_composite"] is None and item["selection_version"] == 0
    assert choose(client, root, generation, item, composite["id"]).status_code == 409
    key = headers()
    adopted = feedback(client, root, composite, "adopted", headers=key)
    assert adopted.status_code == 200, adopted.text
    assert feedback(client, root, composite, "adopted", headers=key).json() == adopted.json()
    assert feedback(client, root, composite, "discarded", headers=key).status_code == 409
    assert feedback(client, root, composite, "discarded").status_code == 409
    assert adopted.json()["composite"]["feedback_version"] == 1
    status = client.get(f"/api/image-sets/{root['id']}/generations/{generation['id']}/status").json()
    assert status["items"][0]["latest_feedback_version"] == 1
    key = headers()
    selected = choose(client, root, generation, item, composite["id"], headers=key)
    assert selected.status_code == 200, selected.text
    assert choose(client, root, generation, item, composite["id"], headers=key).json() == selected.json()
    assert choose(client, root, generation, item, None).status_code == 409
    detail = round_detail(client, root, generation)
    assert detail["items"][0]["current_composite"]["id"] == composite["id"]
    assert detail["items"][0]["selection_version"] == 1
    rejected = feedback(client, root, composite, "discarded", 1, reason="需要重新构图")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["selection"]["composite_id"] is None
    assert rejected.json()["selection"]["row_version"] == 2
    history = client.get(f"/api/image-sets/{root['id']}/composites/{composite['id']}/feedback-history").json()
    assert [(row["previous_feedback"], row["feedback"]) for row in history] == [
        ("adopted", "discarded"), ("undecided", "adopted"),
    ]
    history = client.get(
        f"/api/image-sets/{root['id']}/generations/{generation['id']}/items/{item['id']}/selection-history",
    ).json()
    assert [row["composite_id"] for row in history] == [None, composite["id"]]
    assert all(row["actor_label"] for row in history)
    assert count_calls() == calls


def test_selection_rejects_other_position_round_root_and_new_results_do_not_select(client, generation_ready):
    root = generation_ready
    first = completed(client, root)
    item = first["items"][0]
    composite = item["composite"]
    assert feedback(client, root, composite, "adopted").status_code == 200
    assert choose(client, root, first, first["items"][1], composite["id"]).status_code == 409
    assert choose(client, root, first, item, composite["id"]).status_code == 200
    second = completed(client, current(client, root))
    assert choose(client, root, second, second["items"][0], composite["id"]).status_code == 409
    assert all(row["current_composite"] is None for row in second["items"])
    assert round_detail(client, root, first)["items"][0]["current_composite"]["id"] == composite["id"]
    assert feedback(client, {"id": str(uuid4())}, composite, "discarded", 1).status_code == 404
    assert feedback(client, root, composite, "invented", 1).status_code == 422
    assert feedback(client, root, composite, "discarded", True).status_code == 422


def test_cancelled_round_keeps_feedback_and_choice_management(client, generation_ready):
    root = generation_ready
    generation = start(client, root).json()
    finish_image(generation["items"][0]["operation"]["id"])
    response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel",
                           headers=headers(), json={"expected_generation_version": generation["row_version"]})
    assert response.status_code == 200, response.text
    item = round_detail(client, root, generation)["items"][0]
    assert feedback(client, root, item["composite"], "adopted").status_code == 200
    assert choose(client, root, generation, item, item["composite"]["id"]).status_code == 200
    assert round_detail(client, root, generation)["state"] == "cancelled"
    assert count_calls() == 1


def test_current_stays_explicit_across_local_and_image_versions_with_multiple_adopted(client, generation_ready):
    root = generation_ready
    generation = completed(client, root)
    item, source = generation["items"][0], generation["items"][0]["composite"]
    assert feedback(client, root, source, "adopted").status_code == 200
    assert choose(client, root, generation, item, source["id"]).status_code == 200
    edit_locally(client, root, source)
    edited = round_detail(client, root, generation)["items"][0]["composite"]
    assert feedback(client, root, edited, "adopted").status_code == 200
    assert round_detail(client, root, generation)["items"][0]["current_composite"]["id"] == source["id"]
    prefix, draft = revision(client, root, edited)
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    finish_image(accepted.json()["operation_id"])
    detail = round_detail(client, root, generation)["items"][0]
    assert detail["current_composite"]["id"] == source["id"]
    assert detail["composite"]["feedback"] == "undecided"
    assert choose(client, root, generation, item, edited["id"], 1).status_code == 200
    assert feedback(client, root, source, "discarded", 1).status_code == 200
    assert round_detail(client, root, generation)["items"][0]["current_composite"]["id"] == edited["id"]
    assert feedback(client, root, edited, "undecided", 1).status_code == 200
    assert round_detail(client, root, generation)["items"][0]["current_composite"] is None
