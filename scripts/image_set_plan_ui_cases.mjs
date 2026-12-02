import assert from "node:assert/strict";

export async function verifyPlanning({ evaluate, cdp, waitFor, click, delivery, reload, screenshot, api,
  detail, status, rootId, cases, writes, errors }) {
  const drawer = "[...document.querySelectorAll('.ant-drawer')].find(e=>e.querySelector('.ant-drawer-title')?.textContent==='逐图方案确认')";
  const historyDrawer = "[...document.querySelectorAll('.ant-drawer')].find(e=>e.querySelector('.ant-drawer-title')?.textContent==='方案版本与依据')";
  const plans = (language = "zh") => api(`/api/image-sets/${rootId}/plans?language=${language}`);
  const history = (language = "zh") => api(`/api/image-sets/${rootId}/plans/history?language=${language}`);
  const planningPosts = () => writes.filter(row => row.method === "POST" && row.url.endsWith(`/image-sets/${rootId}/planning`)).length;
  const planSaves = () => writes.filter(row => row.method === "POST" && row.url.endsWith(`/image-sets/${rootId}/plans`)).length;
  const selections = () => writes.filter(row => row.method === "POST" && row.url.endsWith(`/image-sets/${rootId}/plan-selection`)).length;
  async function open(editable = true) {
    await click("预览生成方案");
    await waitFor(() => evaluate(`!!document.querySelector('#plan-purpose-selling-1')&&(${!editable}||!document.querySelector('#plan-purpose-selling-1').disabled)`), "plan editor ready");
  }
  async function close() {
    await click("返回修改", drawer);
    await waitFor(() => evaluate(`!(${drawer})?.classList.contains('ant-drawer-open')`), "plan drawer closed");
  }
  async function fill(selector, text) {
    await waitFor(() => evaluate(`!!document.querySelector(${JSON.stringify(selector)})&&!document.querySelector(${JSON.stringify(selector)}).disabled`), "editable plan field");
    await evaluate(`(() => {const e=document.querySelector(${JSON.stringify(selector)});e.scrollIntoView({block:'center'});e.focus();e.select();})()`);
    if (text) await cdp("Input.insertText", { text });
    else {
      await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Backspace", code: "Backspace", windowsVirtualKeyCode: 8 });
      await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Backspace", code: "Backspace", windowsVirtualKeyCode: 8 });
    }
    await waitFor(() => evaluate(`document.querySelector(${JSON.stringify(selector)}).value===${JSON.stringify(text)}`), "typed plan value");
  }
  async function generate(first = false, language = "zh") {
    const previous = (await plans(language)).version?.id;
    const known = new Set((await history(language)).map(version => version.id));
    const count = planningPosts();
    await click(first ? "AI 策划套图" : "重新策划新版本", drawer);
    const candidate = await waitFor(async () => (await history(language)).find(version =>
      version.source === "ai" && !known.has(version.id)), "new unselected plan candidate", 45000);
    await waitFor(() => evaluate("!document.querySelector('#plan-purpose-selling-1').disabled"), "planning unlock");
    assert.equal(planningPosts(), count + 1);
    assert.equal((await plans(language)).version?.id, previous);
    return candidate;
  }
  async function openVersion(versionId) {
    await click("方案版本与依据", drawer);
    await waitFor(() => evaluate(`(() => {const label=document.querySelector('[data-plan-version-label="${versionId}"]');
      if(!label)return false;const header=label.closest('.ant-collapse-header');
      if(header.getAttribute('aria-expanded')!=='true')header.click();return true;})()`), "history version visible");
    await waitFor(() => evaluate(`!!document.querySelector('[data-plan-version="${versionId}"]')`), "history version expanded");
  }
  async function closeHistory() {
    await evaluate(`(${historyDrawer}).querySelector('.ant-drawer-close').click()`);
    await waitFor(() => evaluate(`!(${historyDrawer})?.classList.contains('ant-drawer-open')`), "history closed");
  }
  async function choose(versionId, { dirty = false, language = "zh" } = {}) {
    const count = selections(), models = planningPosts(), saves = planSaves();
    await openVersion(versionId);
    await click(dirty ? "保存当前稿并采用此版" : "采用此方案", `document.querySelector('[data-plan-version="${versionId}"]')`);
    await waitFor(async () => (await plans(language)).version?.id === versionId, "explicitly selected plan");
    await waitFor(() => evaluate(`document.querySelector('[data-plan-version-label="${versionId}"]').innerText.includes('当前保存版本')`), "selection reflected in UI");
    assert.equal(selections(), count + 1); assert.equal(planningPosts(), models);
    assert.equal(planSaves(), saves + (dirty ? 1 : 0));
    await closeHistory();
  }
  async function save() {
    const count = planSaves();
    await click("保存方案", drawer);
    await waitFor(() => evaluate(`!(${drawer}).innerText.includes('方案有未保存修改')`), "plan saved");
    assert.equal(planSaves(), count + 1);
  }
  async function language(label) {
    await waitFor(async () => {
      if (await evaluate("[...document.querySelectorAll('.ant-select-item-option')].some(e=>e.getClientRects().length)")) return true;
      const point = await evaluate(`(() => {const input=document.querySelector('#set-language');if(input.disabled)return null;
        const select=input.closest('.ant-select');select.scrollIntoView({block:'center'});
        const r=select.getBoundingClientRect();const x=r.x+r.width/2,y=r.y+r.height/2;
        if(!select.contains(document.elementFromPoint(x,y)))return null;return {x,y};})()`);
      if (!point) return false;
      await cdp("Input.dispatchMouseEvent", { type: "mousePressed", button: "left", clickCount: 1, ...point });
      await cdp("Input.dispatchMouseEvent", { type: "mouseReleased", button: "left", clickCount: 1, ...point });
      return false;
    }, "language popup visible");
    await waitFor(() => evaluate(`(() => {const e=[...document.querySelectorAll('.ant-select-item-option')].find(e=>e.textContent.trim()===${JSON.stringify(label)}&&e.getClientRects().length);if(!e)return false;e.click();return true;})()`), "select language");
  }
  async function confirmReload() {
    await click("重新载入最新方案", drawer);
    await click("重新载入最新方案", "document.querySelector('.ant-modal')");
    await waitFor(() => evaluate(`!(${drawer}).innerText.includes('方案版本已变化')`), "plan reload acknowledged");
  }

  assert.equal((await detail()).latest_analysis_id, null);
  await open(); assert.equal(planningPosts(), 0);
  const firstCandidate = await generate(true);
  assert.equal((await plans()).version, null);
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), "");
  await choose(firstCandidate.id);
  const initial = (await plans()).version;
  assert.equal(initial.document.items.length, 10);
  assert.equal((await detail()).latest_analysis_id, null);
  assert.equal((await status()).operation.text_task, "planning");
  cases.push("direct-planning-first-candidate-needs-explicit-selection");

  await fill("#plan-purpose-selling-1", "浏览器保留的人工用途");
  await fill("#plan-copy-selling-1", "");
  await save();
  const manual = (await plans()).version;
  const candidate = await generate();
  let version = (await plans()).version;
  assert.equal(version.document.items[0].purpose.text, "浏览器保留的人工用途");
  assert.equal(version.document.items[0].copy.text, "");
  assert.equal(version.document.items[0].copy.origin, "manual");
  assert.notEqual(candidate.document.items[0].copy.text, "");
  assert.notEqual(candidate.document.items[0].purpose.text, "浏览器保留的人工用途");
  assert.equal(candidate.document.items[0].purpose.user_locked, false);
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), "");
  cases.push("complete-candidate-leaves-manual-head-and-empty-copy-unchanged");

  await fill("#plan-copy-selling-1", "选用前尚未保存的手稿");
  await choose(candidate.id, { dirty: true });
  assert.notEqual((await plans()).version.document.items[0].copy.text, "");
  const savedBeforeChoice = (await history()).find(item => item.document.items[0].copy.text === "选用前尚未保存的手稿");
  assert(savedBeforeChoice); assert.equal(savedBeforeChoice.parent_version_id, manual.id);
  await choose(manual.id);
  assert.equal((await plans()).version.document.items[0].copy.text, "");
  assert.equal((await plans()).version.document.items[0].purpose.text, "浏览器保留的人工用途");
  cases.push("save-unsaved-manuscript-before-selection-and-return-to-old-version-without-model");

  await fill("#plan-copy-detail-4", "详情第四张保留稿");
  await close(); await reload(); await open();
  assert.equal(await evaluate("document.querySelector('#plan-copy-detail-4').value"), "详情第四张保留稿");
  await save(); await close();
  await evaluate("document.querySelector('button[aria-label=\"启用详情图\"]').click()");
  await open();
  assert.equal(await evaluate("!!document.querySelector('#plan-copy-detail-4')"), false);
  await close();
  await evaluate("document.querySelector('button[aria-label=\"启用详情图\"]').click()");
  await open();
  assert.equal(await evaluate("document.querySelector('#plan-copy-detail-4').value"), "详情第四张保留稿");
  await close(); await click("保存草稿");
  await waitFor(() => evaluate("!document.querySelector('#set-info-name').disabled"), "input save complete");
  cases.push("unsaved-plan-reload-and-disabled-position-restoration");

  const chinese = (await plans()).version.id;
  const beforeLanguage = planningPosts();
  await language("马来语"); await open();
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), "");
  assert.equal(planningPosts(), beforeLanguage);
  const malay = await generate(true, "ms");
  await choose(malay.id, { language: "ms" });
  assert.match((await plans("ms")).version.document.items[0].copy.text, /simulasi/);
  await close(); await language("中文"); await open();
  assert.equal(await evaluate("document.querySelector('#plan-purpose-selling-1').value"), "浏览器保留的人工用途");
  assert.equal((await plans()).version.id, chinese);
  assert.equal(planningPosts(), beforeLanguage + 1);
  await close(); await click("保存草稿");
  await waitFor(() => evaluate("!document.querySelector('#set-info-name').disabled"), "language save complete");
  assert.equal((await plans()).stale, false);
  cases.push("language-specific-heads-no-automatic-translation");

  await delivery("pause"); await open();
  await click("重新策划新版本", drawer);
  await waitFor(async () => (await status()).operation.state === "queued", "queued planning");
  assert.equal(await evaluate("document.querySelector('#plan-purpose-selling-1').disabled"), true);
  assert.equal(await evaluate("document.querySelector('.set-upload input[type=file]').disabled"), true);
  await click("取消策划后修改", drawer);
  await waitFor(() => evaluate("!document.querySelector('#plan-purpose-selling-1').disabled"), "cancel planning unlock");
  await fill("#plan-purpose-selling-1", "取消策划后手改用途");
  await click("重新策划新版本", drawer);
  await waitFor(async () => (await status()).operation.state === "queued", "second queued planning");
  await delivery("resume");
  await waitFor(async () => (await status()).operation.state === "succeeded", "planning worker result", 45000);
  await waitFor(() => evaluate("!document.querySelector('#plan-purpose-selling-1').disabled"), "second plan unlock");
  assert.equal((await plans()).version.document.items[0].purpose.text, "取消策划后手改用途");
  cases.push("queued-plan-lock-cancel-edit-explicit-replan");

  const route = `/api/image-sets/${rootId}/plans`;
  const beforeLostSave = planSaves(), beforeLostModel = planningPosts();
  await fill("#plan-copy-selling-1", "断连时保存的方案文案");
  await evaluate(`(() => {window.__planOriginalFetch=window.fetch.bind(window);let lost=false;window.fetch=async(url,init={})=>{
    const response=await window.__planOriginalFetch(url,init);
    if(!lost&&String(url)===${JSON.stringify(route)}&&init.method==='POST'&&response.ok){lost=true;throw new TypeError('fixture lost plan receipt');}
    return response;};})()`);
  await click("保存方案", drawer);
  await waitFor(() => evaluate("document.body.innerText.includes('核验上次提交')"), "pending plan save");
  await close(); await reload(); await open(false);
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), "断连时保存的方案文案");
  await close(); await click("核验上次提交");
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')"), "plan receipt resolved");
  await open(); await confirmReload();
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), "断连时保存的方案文案");
  assert.equal(planSaves(), beforeLostSave + 1); assert.equal(planningPosts(), beforeLostModel);
  cases.push("lost-plan-save-reload-resolve-one-post-no-model");

  const selectionRoute = `/api/image-sets/${rootId}/plan-selection`;
  const beforeLostSelection = selections(), beforeSelectionModels = planningPosts();
  const retainedVersion = (await plans()).version.id;
  await openVersion(candidate.id);
  await evaluate(`(() => {window.__selectionOriginalFetch=window.fetch.bind(window);let lost=false;window.fetch=async(url,init={})=>{
    const response=await window.__selectionOriginalFetch(url,init);
    if(!lost&&String(url)===${JSON.stringify(selectionRoute)}&&init.method==='POST'&&response.ok){lost=true;throw new TypeError('fixture lost selection receipt');}
    return response;};})()`);
  await click("采用此方案", `document.querySelector('[data-plan-version="${candidate.id}"]')`);
  await waitFor(() => evaluate(`(${historyDrawer}).innerText.includes('核验上次提交')`), "pending selection receipt");
  assert.equal((await plans()).version.id, candidate.id);
  assert.equal(await evaluate(`document.querySelector('[data-plan-version="${candidate.id}"] button').disabled`), true);
  await closeHistory(); await close(); await reload(); await open(false);
  await click("核验上次提交", drawer);
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')&&!document.querySelector('#plan-purpose-selling-1').disabled"), "selection receipt resolved");
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), candidate.document.items[0].copy.text);
  assert.equal(selections(), beforeLostSelection + 1); assert.equal(planningPosts(), beforeSelectionModels);
  assert((await history()).some(item => item.id === retainedVersion));
  await choose(retainedVersion);
  cases.push("lost-selection-reload-resolve-one-post-retains-history-and-zero-model");

  await fill("#plan-copy-selling-1", "跨窗口冲突时保留的本地文案");
  const remoteRoot = await detail(); version = (await plans()).version;
  const entry = version.document.items[0];
  const remotePayload = { expected_row_version: remoteRoot.row_version, expected_plan_id: version.id,
    edits: { language: "zh", items: [{ kind: entry.kind, number: entry.number, purpose: entry.purpose.text,
      copy: "另一个窗口保存的文案", prompt: entry.prompt.text, release_fields: [] }] } };
  const remoteStatus = await evaluate(`fetch(${JSON.stringify(route)}, {method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:${JSON.stringify(JSON.stringify(remotePayload))}}).then(r=>r.status)`);
  assert.equal(remoteStatus, 200);
  await close(); await click("刷新记录"); await open();
  await waitFor(() => evaluate(`(${drawer}).innerText.includes('方案版本已变化')`), "plan version conflict");
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), "跨窗口冲突时保留的本地文案");
  assert.equal(await evaluate(`[...(${drawer}).querySelectorAll('button')].find(e=>e.textContent==='保存方案').disabled`), true);
  await confirmReload();
  assert.equal(await evaluate("document.querySelector('#plan-copy-selling-1').value"), "另一个窗口保存的文案");
  cases.push("cross-window-plan-head-conflict-preserves-local-edit");

  await screenshot("planning-light");
  await click("方案版本与依据", drawer);
  await waitFor(() => evaluate("[...document.querySelectorAll('.ant-drawer-title')].some(e=>e.textContent==='方案版本与依据')"), "plan history drawer");
  await waitFor(() => evaluate(`(() => {const e=[...document.querySelectorAll('.ant-drawer')].find(e=>e.querySelector('.ant-drawer-title')?.textContent==='方案版本与依据')?.querySelector('.ant-collapse-header');if(!e)return false;e.click();return true;})()`), "loaded plan history entry");
  await waitFor(() => evaluate("document.body.innerText.includes('人工保存版本')"), "plan version provenance");
  await screenshot("planning-history");
  await closeHistory();
  await close();
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1100, height: 900, deviceScaleFactor: 1, mobile: false });
  await evaluate("localStorage.setItem('productflow.theme','dark')"); await reload(); await open();
  await screenshot("planning-dark-1100");
  assert.equal(await evaluate("document.documentElement.scrollWidth<=innerWidth"), true);
  assert.deepEqual(errors, []);
  cases.push("plan-history-sources-desktop-light-dark");
}
