from __future__ import annotations

import hashlib

import pytest
from test_image_set_analysis import count_calls, run_local, run_model
from test_image_set_generation import finish_image, round_detail
from test_image_set_image_revisions import confirm, revision
from test_image_set_reference_generation import confirmed, generate, preflight
from test_image_set_results import choose, feedback
from test_image_set_workflow_execution import client as client
from test_image_set_workflow_execution import execution_client as execution_client
from test_image_set_workflow_execution import setup
from test_image_set_workflow_persistence import patch, wh

from productflow_backend.infrastructure.db.execution_models import ExecutionOperation
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.infrastructure.image.image_set_provider import read_generation_references


def completed(client):
    root, ctx, url, draft = setup(client)
    draft = confirmed(client, url, draft)
    payload, _ = preflight(client, ctx, url, draft)
    receipt = generate(client, url, payload).json()
    finish_image(receipt['operation_id'])
    generation = round_detail(client, root, receipt['generation'])
    source = generation['items'][0]['composite']
    return root, ctx, url, draft, generation, source


def save_revision(client, prefix, draft, **extra):
    response = client.patch(prefix, headers=wh(client), json={
        'expected_draft_version': draft['row_version'], 'prompt': draft['prompt'], 'copy': draft['copy'],
        'selected_asset_ids': draft['selected_asset_ids'],
        'natural_language_feedback': '背景改为浅蓝色，其他细节与文字不变', **extra,
    })
    assert response.status_code == 200, response.text
    return response.json()


def rewrite(client, prefix, draft, slot):
    key = wh(client)
    payload = {'expected_draft_id': slot['id'], 'expected_draft_version': slot['row_version'],
               'expected_revision_version': draft['row_version']}
    response = client.post(prefix+'/prompt-rewrites', headers=key, json=payload)
    assert response.status_code == 202, response.text
    assert client.post(prefix+'/prompt-rewrites', headers=key, json=payload).json() == response.json()
    op = response.json()['operation_id']
    run_model(op)
    run_local(op)
    return op


def test_rewrite_explicit_selection_parent_current_and_one_image_request(client):
    root, ctx, url, slot, generation, source = completed(client)
    prefix, draft = revision(client, root, source)
    assert draft['context_id'] == ctx['id'] and draft['item_id'] == source['item_id']
    assert client.post(f"/api/image-sets/{root['id']}/composites/{source['id']}/image-revisions",
                       headers=wh(client)).json()['id'] == draft['id']
    draft = save_revision(client, prefix, draft)
    assert draft['input_sha256'] is None and draft['preflight'] is None
    op = rewrite(client, prefix, draft, slot)
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, op).input_snapshot_json
        assert snapshot['source_copy'] == source['copy'] and snapshot['source_visual_prompt'] == source['prompt']
        assert snapshot['source_composite_id'] == source['id']
        assert [a['role'] for a in snapshot['assets']] == ['product_original', 'selected_composite']
    assert client.get(prefix).json()['row_version'] == draft['row_version']
    candidates = client.get(prefix+'/prompt-versions').json()
    assert len(candidates) == 1 and candidates[0]['applicable']
    key = wh(client)
    payload = {'expected_draft_version': draft['row_version'], 'prompt_version_id': candidates[0]['id']}
    response = client.post(prefix+'/prompt-selection', headers=key, json=payload)
    assert response.status_code == 200, response.text
    assert client.post(prefix+'/prompt-selection', headers=key, json=payload).json() == response.json()
    draft = response.json()
    assert draft['selected_prompt_version_id'] == candidates[0]['id']
    assert draft['input_sha256'] is None and count_calls() == 2
    checked = client.post(prefix+'/preflight', headers=wh(client),
                          json={'expected_draft_version': draft['row_version']})
    assert checked.status_code == 200, checked.text
    draft = checked.json()
    # A save after editing back to the same content preserves candidate provenance and preflight.
    unchanged = {key: draft[key] for key in ("prompt", "copy", "selected_asset_ids", "natural_language_feedback")}
    unchanged["expected_draft_version"] = draft["row_version"]
    save_key = wh(client)
    for headers in (save_key, save_key, wh(client)):
        assert client.patch(prefix, headers=headers, json=unchanged).json() == draft
    stale = {**unchanged, "expected_draft_version": draft["row_version"] - 1}
    assert client.patch(prefix, headers=wh(client), json=stale).status_code == 409
    summary = draft['preflight']['input_summary']
    assert summary['source_composite_id'] == source['id'] and summary['image_count'] == 2
    key = wh(client)
    accepted = confirm(client, prefix, draft, headers=key)
    assert accepted.status_code == 202, accepted.text
    assert confirm(client, prefix, draft, headers=key).json() == accepted.json()
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, accepted.json()['operation_id']).input_snapshot_json
        assert snapshot['revision_row_version'] == draft['row_version']
        assert snapshot['revision_prompt_version_id'] == candidates[0]['id']
        assert snapshot['base_prompt'] == summary['compiled_prompt']
    images = read_generation_references(snapshot)
    assert len(images) == 2 and hashlib.sha256(images[0].bytes_data).hexdigest() == source['sha256']
    assert slot['reference_asset_id'] not in [a['id'] for a in snapshot['assets']]
    finish_image(accepted.json()['operation_id'])
    finish_image(accepted.json()['operation_id'])
    result = round_detail(client, root, generation)
    v2 = result['items'][0]['composite']
    assert v2['parent_composite_id'] == source['id'] and count_calls() == 3
    assert feedback(client, root, v2, 'adopted').status_code == 200
    assert choose(client, root, generation, result['items'][0], v2['id']).status_code == 200
    prefix, draft = revision(client, root, source, prompt='仅调整光线，保留全部文字')
    receipt = confirm(client, prefix, draft)
    assert receipt.status_code == 202, receipt.text
    finish_image(receipt.json()['operation_id'])
    result = round_detail(client, root, generation)
    v3 = result['items'][0]['composite']
    assert v3['version_no'] == 3 and v3['parent_composite_id'] == source['id']
    assert result['items'][0]['current_composite']['id'] == v2['id']
    assert v3['feedback'] == 'undecided' and count_calls() == 4
    for image in (source, v2, v3):
        assert hashlib.sha256(client.get(image['download_url']).content).hexdigest() == image['sha256']


@pytest.mark.parametrize('changed', ['feedback', 'prompt', 'copy', 'slot'])
def test_stale_rewrite_cannot_overwrite_draft_or_preflight(client, changed):
    root, _, url, slot, _, source = completed(client)
    prefix, draft = revision(client, root, source)
    draft = save_revision(client, prefix, draft)
    rewrite(client, prefix, draft, slot)
    candidate = client.get(prefix+'/prompt-versions').json()[0]
    if changed == 'slot':
        assert patch(client, url, slot, copy='later').status_code == 200
    else:
        field = 'natural_language_feedback' if changed == 'feedback' else changed
        draft = save_revision(client, prefix, draft, **{field: 'later'})
    before = client.get(prefix).json()
    response = client.post(prefix+'/prompt-selection', headers=wh(client), json={
        'expected_draft_version': draft['row_version'], 'prompt_version_id': candidate['id'],
    })
    assert response.status_code == 409, response.text
    assert client.get(prefix).json() == before
    assert not client.get(prefix+'/prompt-versions').json()[0]['applicable'] and count_calls() == 2


def test_cancelled_reference_round_continues_after_original_slot_plan_changes(client):
    root, ctx, url, slot, generation, source = completed(client)
    response = client.post(f"/api/image-sets/{root['id']}/generations/{generation['id']}/cancel", headers=wh(client),
                           json={'expected_generation_version': generation['row_version']})
    assert response.status_code == 200, response.text
    assert patch(client, url, slot, copy='new planning draft').status_code == 200
    prefix, draft = revision(client, root, source)
    assert draft['creates_new_round']
    receipt = confirm(client, prefix, draft)
    assert receipt.status_code == 202, receipt.text
    finish_image(receipt.json()['operation_id'])
    result = client.get(f"/api/image-sets/{root['id']}/generations/{receipt.json()['generation_id']}").json()
    assert result['context_id'] == ctx['id'] and result['kind'] == 'single_revision' and len(result['items']) == 1
    assert result['items'][0]['composite']['parent_composite_id'] == source['id'] and count_calls() == 2
    assert round_detail(client, root, generation)['cancel_requested']


@pytest.mark.parametrize('status', [200, 500])
def test_reference_revision_images_sdk_exact_base_original_and_no_hidden_retry(client, monkeypatch, status):
    import base64
    from email import policy
    from email.parser import BytesParser

    import httpx
    from test_image_set_image_provider import images_binding
    from test_image_sets import png

    from productflow_backend.infrastructure.storage import LocalStorage

    root, _, _, slot, generation, source = completed(client)
    images_binding(monkeypatch)
    prefix, draft = revision(client, root, source, prompt='只改背景，保留图中文字')
    accepted = confirm(client, prefix, draft)
    assert accepted.status_code == 202, accepted.text
    with get_session_factory()() as session:
        snapshot = session.get(ExecutionOperation, accepted.json()['operation_id']).input_snapshot_json
    base = client.get(source['download_url']).content
    original = LocalStorage().resolve(snapshot['assets'][0]['normalized_path']).read_bytes()
    target = client.get(f"/api/image-sets/{root['id']}/reference-assets/{slot['reference_asset_id']}").json()
    target_bytes = client.get(target['content_url']).content
    requests = []

    def respond(request):
        assert request.url.host == 'provider.invalid' and request.url.path == '/v1/images/edits'
        body = request.read()
        requests.append(body)
        message = BytesParser(policy=policy.default).parsebytes(
            b'Content-Type: '+request.headers['content-type'].encode()+b'\r\n\r\n'+body)
        parts = list(message.iter_parts())
        assert [p.get_payload(decode=True) for p in parts if p.get_filename()] == [base, original]
        fields = {p.get_param('name', header='content-disposition'): p.get_payload(decode=True)
                  for p in parts if not p.get_filename()}
        assert fields['n'] == b'1'
        assert fields['prompt'].decode() == draft['preflight']['input_summary']['compiled_prompt']
        assert target_bytes not in body and base64.b64encode(target_bytes) not in body
        assert target['content_url'].encode() not in body
        if status == 500:
            return httpx.Response(500, json={'error': {'message': 'synthetic unknown'}})
        return httpx.Response(200, json={'created': 1, 'data': [{'b64_json': base64.b64encode(png()).decode()}]})

    monkeypatch.setattr('productflow_backend.infrastructure.image.images_provider.single_request_http_client',
                        lambda *_: httpx.Client(transport=httpx.MockTransport(respond)))
    finish_image(accepted.json()['operation_id'])
    finish_image(accepted.json()['operation_id'])
    assert len(requests) == 1 and count_calls() == 2
    operation = round_detail(client, root, generation)['items'][0]['operation']
    assert operation['state'] == ('succeeded' if status == 200 else 'unknown')


def test_revision_can_explicitly_add_frozen_originals_omitted_from_first_image(client):
    from test_image_set_workflow_persistence import context, draft_url, ready, ref
    from test_image_sets import png, upload

    root = ready(client)
    response = upload(client, root, [('angle.png', png(70, 80), 'image/png')])
    assert response.status_code == 200, response.text
    root = response.json()
    ctx = context(client, root)
    url = draft_url(root, ctx, 0)
    target = ref(client, root, png(40, 50)).json()
    slot = patch(client, url, client.get(url).json(), reference_asset_id=target['id']).json()
    slot = confirmed(client, url, slot)
    payload, _ = preflight(client, ctx, url, slot)
    receipt = generate(client, url, payload).json()
    finish_image(receipt['operation_id'])
    source = round_detail(client, root, receipt['generation'])['items'][0]['composite']
    prefix, draft = revision(client, root, source)
    assert len(draft['assets']) == 2 and len(draft['selected_asset_ids']) == 1
    assert draft['preflight']['input_summary']['image_count'] == 2
    draft = save_revision(client, prefix, draft, selected_asset_ids=[a['id'] for a in draft['assets']])
    response = client.post(prefix+'/preflight', headers=wh(client),
                           json={'expected_draft_version': draft['row_version']})
    assert response.status_code == 200 and response.json()['preflight']['input_summary']['image_count'] == 3
    assert count_calls() == 1
