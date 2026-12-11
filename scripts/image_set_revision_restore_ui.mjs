import assert from "node:assert/strict";

// Real Hook/UI regression in the existing guarded mock PG/Redis runner.
export async function verifyRevisionRestoration({ api, evaluate, click, wait, step, fill, screenshot,
  config, writes, reload, navigate, readyPanel, web, cdp }) {
  const fixture = config.fixtures.revision_restoration;
  const panel = "document.querySelector('.set-workflow-panel')";
  const pointer = `productflow.workflow.revision:${fixture.environment}:${fixture.root}:${fixture.context}:${fixture.item}`;
  const viewKey = `productflow.workflow.view:${fixture.root}:${fixture.context}:${fixture.item}`;
  const path = draft => `/api/image-sets/${fixture.root}/image-revisions/${draft.id}`;
  const labels = ["本次修改要求", "修改提示词", "修改后的准确文案"];
  const passed = [];
  const originalDrafts = await Promise.all(fixture.drafts.map(draft => api(path(draft))));
  const historyPath = `/api/image-sets/${fixture.root}/items/${fixture.item}/composites?context_id=${fixture.context}`;
  const history = await api(historyPath);
  const roundPath = `/api/image-sets/${fixture.root}/generations/${fixture.generation}`;
  const selection = async () => (await api(roundPath)).items.find(row => row.id === fixture.position).current_composite.id;
  await evaluate(`sessionStorage.setItem('productflow.image-set.workbench-mode','reference');
    sessionStorage.setItem('productflow.workflow.context:${fixture.root}',${JSON.stringify(fixture.context)});
    sessionStorage.setItem(${JSON.stringify(pointer)},${JSON.stringify(fixture.drafts[0].id)});
    sessionStorage.setItem(${JSON.stringify(viewKey)},${JSON.stringify(fixture.versions[0])});`);
  if (config.disabled) {
    const draft = fixture.drafts[0];
    const backup = { prompt: "关闭功能后保留的未保存提示词", copy: "未保存文案", natural_language_feedback: "未保存修改要求",
      selected_asset_ids: draft.assets.map(a => a.id), baseVersion: draft.row_version, dirty: true };
    await evaluate(`sessionStorage.setItem(${JSON.stringify(`${pointer}:${draft.id}`)},${JSON.stringify(JSON.stringify(backup))})`);
  }
  await navigate(`${web}/product-images?set=${fixture.root}`); await readyPanel(); await step(3);
  async function state() {
    return evaluate(`(() => {const root=${panel},id=sessionStorage.getItem(${JSON.stringify(pointer)});
      return {id, values:${JSON.stringify(labels)}.map(label=>root.querySelector('textarea[aria-label="'+label+'"]')?.value),
        extra:[...root.querySelectorAll('input[type=checkbox]')].filter(e=>!e.closest('.set-result-review'))[1]?.checked,
        dirty:root.innerText.includes('本图有未保存修改'), backup:sessionStorage.getItem(${JSON.stringify(pointer)}+':'+id)};})()`);
  }
  async function loaded() {
    await wait(() => evaluate(`Boolean(${panel}?.querySelector('textarea[aria-label="本次修改要求"]'))`), "revision inputs loaded");
  }
  await loaded();
  if (config.disabled) {
    const before = await state(), count = writes.length;
    assert.equal(before.values[0], "未保存修改要求"); assert.equal(before.extra, true); assert(before.dirty);
    assert(await evaluate(`(() => {const buttons=[...${panel}.querySelectorAll('button')].filter(e=>['以查看版本为修改基准','保存改稿草稿','预检并生成修改版'].includes(e.textContent.replaceAll(' ','')));
      return buttons.length===3&&buttons.every(e=>e.disabled);})()`));
    await reload(); await step(3); await loaded(); assert.deepEqual(await state(), before);
    assert.equal(writes.length, count); assert.deepEqual(await Promise.all(fixture.drafts.map(draft => api(path(draft)))), originalDrafts);
    assert.equal(await selection(), fixture.versions[1]);
    await screenshot("s7-disabled-unsaved-revision-restored");
    return ["s7-disabled-restoration-keeps-backup-without-enabling-writes"];
  }
  async function view(index) {
    await evaluate("document.querySelector('[aria-label=查看成图版本]').focus()");
    for (const type of ["keyDown", "keyUp"]) await cdp("Input.dispatchKeyEvent", { type, key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
    await wait(() => evaluate(`(() => {const e=[...document.querySelectorAll('.ant-select-item-option')].find(e=>e.title==='成图 V${index+1}'&&e.getClientRects().length);
      if(!e)return false;e.click();return true;})()`), "select revision version");
    await wait(() => evaluate(`sessionStorage.getItem(${JSON.stringify(viewKey)})===${JSON.stringify(fixture.versions[index])}`), "view identity updated");
  }
  async function begin(index) {
    const before = writes.filter(r => r.url.endsWith(`/composites/${fixture.versions[index]}/image-revisions`)).length;
    await click("以查看版本为修改基准", panel);
    await wait(() => writes.filter(r => r.url.endsWith(`/composites/${fixture.versions[index]}/image-revisions`)).length === before + 1, "begin request sent");
    await wait(() => evaluate(`(() => {const e=[...${panel}.querySelectorAll('button')].find(e=>e.textContent==='以查看版本为修改基准');
      return (e&&!e.disabled)||${panel}.innerText.includes('服务器草稿已更新');})()`), "begin settled");
    await wait(async () => (await state()).id === fixture.drafts[index].id, "correct revision draft");
  }
  async function edit(values, extra) {
    for (const [index, label] of labels.entries()) await fill(`textarea[aria-label="${label}"]`, values[index]);
    await evaluate(`(() => {const e=[...${panel}.querySelectorAll('input[type=checkbox]')].filter(e=>!e.closest('.set-result-review'))[1];if(e.checked!==${extra})e.click();})()`);
    await wait(async () => (await state()).extra === extra, "explicit supplementary original selection");
  }
  const beforeRestore = writes.length;
  await edit(["V1 未保存修改要求", "V1 未保存提示词", "V1 未保存文案"], true);
  const first = await state(); assert(first.dirty);
  await begin(0); assert.deepEqual(await state(), first, "Repeated base selection must preserve all unsaved input and its backup");
  passed.push("s7-repeat-base-keeps-four-fields-dirty-backup");
  await view(1); await begin(1); await edit(["V2 未保存修改要求", "V2 未保存提示词", "V2 未保存文案"], false);
  const second = await state();
  await view(0); await begin(0); assert.deepEqual(await state(), first);
  await reload(); await step(3); await loaded(); assert.deepEqual(await state(), first);
  await view(1); await begin(1); assert.deepEqual(await state(), second);
  await view(0); await begin(0); assert.deepEqual(await state(), first);
  assert.deepEqual(await Promise.all(fixture.drafts.map(draft => api(path(draft)))), originalDrafts);
  assert.deepEqual(await api(historyPath), history); assert.equal(await selection(), fixture.versions[1]);
  assert(writes.slice(beforeRestore).every(r => /\/composites\/[^/]+\/image-revisions$/.test(r.url)), "Restoration must not save or generate");
  passed.push("s7-two-unsaved-bases-switch-refresh-no-save-no-selection-change");
  const original = originalDrafts[0];
  const changed = await api(path(original), { expected_draft_version: original.row_version, prompt: "另一标签的提示词",
    copy: "服务器文案", selected_asset_ids: original.selected_asset_ids, natural_language_feedback: "服务器修改要求" }, "PATCH");
  await begin(0);
  await wait(() => evaluate(`${panel}.innerText.includes('服务器草稿已更新')`), "restored old baseVersion triggers conflict");
  assert.deepEqual(await state(), first);
  const stale = JSON.parse(first.backup);
  const status = await evaluate(`(async()=>{const r=await fetch(${JSON.stringify(path(original))},{method:'PATCH',headers:{'Content-Type':'application/json',
    'X-Image-Set-Environment':${JSON.stringify(fixture.environment)},'Idempotency-Key':crypto.randomUUID()},body:JSON.stringify(${JSON.stringify({
      expected_draft_version: stale.baseVersion, prompt: stale.prompt, copy: stale.copy,
      selected_asset_ids: stale.selected_asset_ids, natural_language_feedback: stale.natural_language_feedback })})});return r.status;})()`);
  assert.equal(status, 409); assert.deepEqual(await api(path(original)), changed); assert.deepEqual(await state(), first);
  passed.push("s7-restored-old-version-preserves-local-input-and-cas-conflict");
  await click("核对后保存本地内容", panel);
  await wait(async () => (await api(path(original))).prompt === first.values[1], "explicit conflict save");
  await wait(async () => !(await state()).dirty, "explicit save clears dirty");
  let saved = await api(path(original)), backup = JSON.parse((await state()).backup);
  assert.equal(backup.baseVersion, saved.row_version); assert.deepEqual((await state()).values, first.values);
  await edit(["正常保存修改要求", "正常保存提示词", "正常保存文案"], false);
  await click("保存改稿草稿", panel);
  await wait(async () => (await api(path(original))).prompt === "正常保存提示词", "ordinary save updates input");
  await wait(async () => !(await state()).dirty, "ordinary save clears dirty");
  saved = await api(path(original)); backup = JSON.parse((await state()).backup);
  assert.equal(backup.baseVersion, saved.row_version);
  await edit(["将放弃的修改要求", "将放弃的提示词", "将放弃的文案"], true);
  const latest = await api(path(original), { expected_draft_version: saved.row_version, prompt: "明确采用的服务器提示词",
    copy: "明确采用的服务器文案", selected_asset_ids: saved.selected_asset_ids, natural_language_feedback: "明确采用的服务器要求" }, "PATCH");
  await begin(0); await wait(() => evaluate(`${panel}.innerText.includes('服务器草稿已更新')`), "second conflict");
  await click("使用服务器版本", panel);
  await wait(async () => !(await state()).dirty, "explicit server selection clears dirty");
  assert.deepEqual((await state()).values, [latest.natural_language_feedback, latest.prompt, latest.copy]);
  assert.equal(JSON.parse((await state()).backup).baseVersion, latest.row_version);
  await reload(); await step(3); await loaded(); assert.equal((await state()).dirty, false);
  assert.deepEqual(await api(historyPath), history); assert.equal(await selection(), fixture.versions[1]);
  await screenshot("s7-restoration-explicit-save-conflict-server-choice");
  passed.push("s7-explicit-save-and-server-choice-update-input-without-new-result");
  return passed;
}
