import assert from "node:assert/strict";

export async function verifyResults({ evaluate, cdp, waitFor, click, delivery, reload, screenshot, api,
  detail, rootId, cases, writes, errors, webBase }) {
  const whiteCard = "[...document.querySelectorAll('.set-generated-card')].find(e=>e.querySelector('.ant-card-head-title')?.textContent.includes('白底'))";
  const resultScope = "document.querySelector('.set-results')";
  const drawer = "[...document.querySelectorAll('.ant-drawer-open')].find(e=>e.querySelector('.ant-drawer-title')?.textContent==='修改画面')";
  const modal = "[...document.querySelectorAll('.ant-modal')].find(e=>e.getClientRects().length)";
  const rounds = () => api(`/api/image-sets/${rootId}/generations`);
  const round = id => api(`/api/image-sets/${rootId}/generations/${id}`);
  const first = (await rounds())[0];
  const white = value => value.items.find(item => item.kind === "white");
  const original = white(await round(first.id)).composite;
  async function waitCard(text, scope = whiteCard) {
    await waitFor(() => evaluate(`(${scope})?.innerText.includes(${JSON.stringify(text)})`), `card ${text}`);
  }
  async function fillPrompt(text) {
    await waitFor(() => evaluate("!!document.querySelector('#image-revision-prompt')&&!document.querySelector('#image-revision-prompt').disabled"), "revision prompt ready");
    await evaluate("document.querySelector('#image-revision-prompt').focus();document.querySelector('#image-revision-prompt').select()");
    await cdp("Input.insertText", { text });
    await waitFor(() => evaluate(`document.querySelector('#image-revision-prompt').value===${JSON.stringify(text)}`), "prompt entered");
  }
  async function closeRevision() {
    await click("返回修改", drawer);
    await waitFor(() => evaluate(`!(${drawer})`), "revision closed");
  }
  async function checkReady() {
    await click("保存并检查输入", drawer);
    await waitFor(() => evaluate(`(${drawer})?.innerText.includes('输入检查通过')`), "revision preflight ready");
  }
  async function confirm() {
    await click("确认并重做此图", drawer); await click("确认并重做此图", modal);
  }
  async function escape() {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await waitFor(() => evaluate("document.querySelectorAll('.ant-drawer-open').length===0"), "audit closed by keyboard");
  }
  await click("采用", whiteCard); await waitCard("已采用");
  await click("设为当前成品", whiteCard);
  await waitFor(async () => white(await round(first.id)).current_composite?.id === original.id, "explicit current selection");
  await reload(); await waitCard("当前成品");
  assert(await evaluate(`(${whiteCard}).querySelector('img').src.endsWith('/${original.id}/content')`));
  cases.push("adoption-separate-from-current-choice-persisted-after-reload");

  await click("修改画面", whiteCard);
  await fillPrompt("浏览器修订：保持原商品结构，增加柔和背景。");
  const draftId = await evaluate(`sessionStorage.getItem('productflow.image-set.revision:${rootId}:${original.id}')`);
  assert(draftId);
  const revisionUrl = `/api/image-sets/${rootId}/image-revisions/${draftId}`;
  const created = await api(revisionUrl);
  assert.equal(created.source_composite.id, original.id);
  assert.equal(created.source_composite.copy, "");
  assert.equal(created.assets[0].primary, true);
  assert.equal(created.source_base_url, `/api/image-sets/${rootId}/composites/${original.id}/base`);
  await reload(); await click("修改画面", whiteCard);
  await waitFor(() => evaluate("document.querySelector('#image-revision-prompt')?.value==='浏览器修订：保持原商品结构，增加柔和背景。'"), "dirty revision restored");
  cases.push("selected-history-base-empty-copy-and-unsaved-prompt-restored");

  await api(revisionUrl, { expected_draft_version: created.row_version, prompt: "另一个标签页保存的提示词",
    selected_asset_ids: created.selected_asset_ids }, "PATCH");
  await click("保存并检查输入", drawer);
  await waitFor(() => evaluate(`(${drawer})?.innerText.includes('服务端草稿已有更新')`), "revision CAS conflict");
  assert.equal(await evaluate("document.querySelector('#image-revision-prompt').value"), "浏览器修订：保持原商品结构，增加柔和背景。");
  await click("读取服务端修订草稿", drawer); await click("完成", modal);
  await waitFor(() => evaluate("document.querySelector('#image-revision-prompt').value==='另一个标签页保存的提示词'"), "explicit server reload");
  await fillPrompt("浏览器确认：增加柔和背景，保持商品关键结构。");
  await checkReady(); await screenshot("08-revision-dark-desktop");
  cases.push("revision-cross-tab-CAS-preserves-input-explicit-reload-and-preflight");

  await delivery("pause");
  await evaluate(`(() => {window.__revisionFetch=window.fetch.bind(window);let lost=false;window.fetch=async(url,init={})=>{
    const response=await window.__revisionFetch(url,init);if(!lost&&init.method==='POST'&&String(url).includes('/image-revisions/')&&String(url).endsWith('/confirm')&&response.ok){
      lost=true;await response.clone().arrayBuffer();throw new TypeError('synthetic lost revision acceptance');}return response;};})()`);
  await confirm();
  await waitFor(() => evaluate("!!sessionStorage.getItem('productflow.image-set.pending')"), "uncertain revision receipt");
  const accepted = await waitFor(async () => { const value = await api(revisionUrl);
    return value.accepted_operation_id && value; }, "revision actually accepted before testing lost response");
  const confirmations = () => writes.filter(item => item.method === "POST" && item.url.endsWith(`${draftId}/confirm`)).length;
  assert.equal(confirmations(), 1);
  await evaluate("window.fetch=window.__revisionFetch");
  await click("核验上次提交", drawer);
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')"), "accepted revision resolved");
  assert.equal(confirmations(), 1);
  await waitFor(() => evaluate(`(${drawer})?.innerText.includes('画面重做已受理')`), "accepted draft restored");
  await closeRevision();
  await waitCard("排队");
  assert.equal(white(await round(first.id)).current_composite.id, original.id);
  assert.equal(await evaluate(`[...(${whiteCard}).querySelectorAll('button')].find(e=>e.textContent==='修改画面').disabled`), true);
  const other = (await round(first.id)).items.find(item => item.kind === "selling").composite;
  await api(`/api/image-sets/${rootId}/composites/${other.id}/feedback`, {
    expected_feedback_version: other.feedback_version, feedback: "adopted" }, "PUT");
  const sellingCard = "[...document.querySelectorAll('.set-generated-card')].find(e=>e.querySelector('.ant-card-head-title')?.textContent.includes('卖点'))";
  await waitCard("已采用", sellingCard);
  cases.push("other-tab-feedback-refreshes-from-lightweight-status-while-revision-active");
  await delivery("resume");
  const revised = await waitFor(async () => { const value = white(await round(first.id));
    return value.operation.id === accepted.accepted_operation_id && value.operation.state === "succeeded" && value; }, "revision automatically composed", 60000);
  await waitCard("成品已保存");
  assert.equal(revised.current_composite.id, original.id);
  assert.equal(revised.composite.feedback, "undecided");
  assert.equal(revised.composite.copy, original.copy);
  assert.equal(confirmations(), 1);
  assert(await evaluate(`(${whiteCard}).querySelector('img').src.endsWith('/${original.id}/content')`));
  cases.push("lost-revision-confirmation-resolves-once-old-round-polled-current-preserved");

  await click("查看本轮最新成品", whiteCard); await waitCard("待定");
  await click("采用", whiteCard); await waitCard("已采用");
  assert.equal(white(await round(first.id)).current_composite.id, original.id);
  await click("设为当前成品", whiteCard);
  await waitFor(async () => white(await round(first.id)).current_composite.id === revised.composite.id, "explicit replacement");
  await waitFor(() => evaluate(`[...(${whiteCard}).querySelectorAll('button')].some(e=>e.textContent==='清除当前成品')`), "current UI refreshed");
  await click("弃用", whiteCard); await waitCard("已弃用");
  assert.equal(white(await round(first.id)).current_composite, null);
  await click("反馈与选择记录", whiteCard);
  await waitFor(() => evaluate("document.body.innerText.includes('已清除选择')&&document.body.innerText.includes('共享管理员')"), "audit human labels");
  await screenshot("09-feedback-selection-audit"); await escape();
  cases.push("multiple-adopted-explicit-replacement-revocation-clears-current-audit-keyboard");

  await delivery("pause");
  await click("修改画面", whiteCard); await checkReady(); await confirm();
  await waitFor(() => evaluate(`(${drawer})?.innerText.includes('画面重做已受理')`), "second revision queued");
  await closeRevision();
  await click("取消本轮", resultScope); await click("取消本轮", modal);
  await waitFor(async () => (await round(first.id)).state === "cancelled", "old round terminal");
  await waitFor(() => evaluate(`[...(${whiteCard}).querySelectorAll('button')].some(e=>e.textContent==='从此图创建单张新修订轮'&&!e.disabled)`), "cancelled source continuation");
  await click("从此图创建单张新修订轮", whiteCard);
  await checkReady(); await confirm();
  const single = await waitFor(async () => (await rounds()).find(entry => entry.kind === "single_revision"), "new single round");
  assert.equal((await round(single.id)).items.length, 1);
  assert.equal((await round(single.id)).items[0].current_composite, null);
  await closeRevision(); await delivery("resume");
  await waitFor(async () => (await round(single.id)).state === "finished", "single round finished", 60000);
  await waitFor(() => evaluate("document.querySelectorAll('.set-generated-card').length===1&&document.body.innerText.includes('单张修订轮')"), "single round shown");
  assert.equal((await round(first.id)).state, "cancelled");
  await evaluate("localStorage.setItem('productflow.theme','light')"); await reload();
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await waitFor(() => evaluate("document.querySelectorAll('.set-generated-card img').length===1"), "new round reload");
  await screenshot("10-single-revision-light");
  cases.push("cancelled-source-creates-single-new-round-old-cancellation-and-independent-choice-retained");
  await click("成品版本", whiteCard);
  const sourceHistory = `[...document.querySelectorAll('.ant-drawer-open .ant-card')].find(e=>e.querySelector('img')?.src.endsWith('/${revised.composite.id}/content'))`;
  await click("查看所属轮次", sourceHistory);
  await waitFor(() => evaluate("document.querySelectorAll('.set-generated-card').length===2&&document.body.innerText.includes('本轮已取消')"), "history selects its original round");
  assert.equal((await round(single.id)).items[0].current_composite, null);
  cases.push("cross-round-history-links-to-owning-round-without-changing-selection");

  // A distinct fixture checks capacity and per-root editor isolation using real API/DB records.
  const initial = await detail();
  const configuration = structuredClone(initial.draft);
  configuration.types.selling.enabled = true; configuration.types.selling.count = 1;
  configuration.types.white.enabled = false;
  const many = await api("/api/image-sets", { draft: configuration, title: "六张历史原图验收" }, "POST");
  const uploaded = await evaluate(`(async()=>{const blob=await(await fetch(${JSON.stringify(initial.assets[0].preview_url)})).blob();const body=new FormData();
    body.append('expected_row_version',${JSON.stringify(String(many.row_version))});for(let i=0;i<6;i++)body.append('images',blob,'角度-'+i+'.png');
    const r=await fetch('/api/image-sets/${many.id}/assets',{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()},body});
    if(!r.ok)throw new Error('capacity fixture upload '+r.status);return r.json();})()`);
  const layout = { x: 40, y: 40, box_width: 720, box_height: 160, font_size: 32 };
  const manual = await api(`/api/image-sets/${many.id}/plans`, { expected_row_version: uploaded.row_version, expected_plan_id: null,
    edits: { language: "zh", items: [{ kind: "selling", number: 1, purpose: "正面", copy: "商品展示", prompt: "依据商品原图展示，无营销文字。", layout }] } }, "POST");
  const manyRound = await api(`/api/image-sets/${many.id}/generations`, { expected_row_version: manual.row_version,
    plan_version_id: manual.version.id, language: "zh" }, "POST");
  const completed = await waitFor(async () => { const value = await api(`/api/image-sets/${many.id}/generations/${manyRound.id}`);
    return value.state === "finished" && value; }, "six-original fixture generation", 60000);
  await cdp("Page.navigate", { url: `${webBase}/product-images?set=${many.id}` });
  await waitFor(() => evaluate("document.querySelectorAll('.set-generated-card img').length===1"), "second root page");
  const card = "document.querySelector('.set-generated-card')";
  await click("修改画面", card);
  await waitFor(() => evaluate(`(${drawer})?.querySelectorAll('input[type=checkbox]').length===6`), "historical six originals");
  const checkboxes = await evaluate(`(() => {const rows=[...(${drawer}).querySelectorAll('input[type=checkbox]')];return rows.map(e=>({checked:e.checked,disabled:e.disabled}));})()`);
  assert.equal(checkboxes[0].checked, true); assert.equal(checkboxes[0].disabled, true);
  assert.equal(checkboxes.filter(row => row.checked).length, 1);
  await evaluate(`for(const e of (${drawer}).querySelectorAll('input[type=checkbox]'))if(!e.disabled&&!e.checked)e.click()`);
  await waitFor(() => evaluate(`(${drawer}).innerText.includes('本次输入 7/6')`), "overcapacity explicit");
  assert.equal(await evaluate(`[...(${drawer}).querySelectorAll('button')].find(e=>e.textContent==='保存并检查输入').disabled`), true);
  await evaluate(`[...(${drawer}).querySelectorAll('input[type=checkbox]')].at(-1).click()`);
  await checkReady();
  await evaluate(`(${drawer}).querySelector('.ant-drawer-body').scrollTop=(${drawer}).querySelector('.ant-drawer-body').scrollHeight`);
  await screenshot("11-primary-and-explicit-reference-subset");
  const manyDraftId = await evaluate(`sessionStorage.getItem('productflow.image-set.revision:${many.id}:${completed.items[0].composite.id}')`);
  const selected = await api(`/api/image-sets/${many.id}/image-revisions/${manyDraftId}`);
  assert.equal(selected.assets.length, 6); assert.equal(selected.selected_asset_ids.length, 5);
  assert(selected.selected_asset_ids.includes(selected.assets[0].id));
  assert.notEqual(manyDraftId, draftId);
  assert.equal((await api(revisionUrl)).accepted_operation_id, accepted.accepted_operation_id);
  cases.push("six-original-primary-required-explicit-five-subset-capacity-and-root-draft-isolation");
  assert.deepEqual(errors, []);
}
