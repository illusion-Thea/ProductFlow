"""Two saved bases and two originals for the guarded S7 browser recovery checks."""
from test_image_set_generation import finish_image, round_detail
from test_image_set_image_revisions import confirm, revision
from test_image_set_reference_generation import confirmed, generate, preflight
from test_image_set_results import choose, feedback
from test_image_set_workflow_persistence import context, draft_url, patch, ready, ref, wh
from test_image_sets import png, upload


def revision_restoration(client):
    root = ready(client)
    response = upload(client, root, [("extra-original.png", png(80, 120), "image/png")])
    assert response.status_code == 200, response.text
    root = response.json()
    ctx = context(client, root)
    url = draft_url(root, ctx)
    reference = ref(client, root).json()
    draft = patch(client, url, client.get(url).json(), reference_asset_id=reference["id"]).json()
    payload, _ = preflight(client, ctx, url, confirmed(client, url, draft))
    accepted = generate(client, url, payload)
    assert accepted.status_code == 202, accepted.text
    receipt = accepted.json()
    finish_image(receipt["operation_id"])
    generation = round_detail(client, root, receipt["generation"])
    first = generation["items"][0]["composite"]
    prefix, saved = revision(client, root, first)
    accepted = confirm(client, prefix, saved)
    assert accepted.status_code == 202, accepted.text
    finish_image(accepted.json()["operation_id"])
    generation = round_detail(client, root, generation)
    position = generation["items"][0]
    second = position["composite"]
    assert second["version_no"] == 2
    assert feedback(client, root, second, "adopted").status_code == 200
    assert choose(client, root, generation, position, second["id"]).status_code == 200
    drafts = []
    for source in [first, second]:
        result = client.post(f"/api/image-sets/{root['id']}/composites/{source['id']}/image-revisions",
                             headers=wh(client))
        assert result.status_code == 201, result.text
        value = result.json()
        assert len(value["assets"]) == 2 and value["accepted_operation_id"] is None
        drafts.append(value)
    return {"root": root["id"], "context": ctx["id"], "environment": ctx["environment"],
            "item": position["item_id"], "generation": generation["id"], "position": position["id"],
            "versions": [first["id"], second["id"]], "drafts": drafts}
