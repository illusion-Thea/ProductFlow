import assert from "node:assert/strict";

export async function verifyGeneration({ evaluate, cdp, waitFor, click, delivery, reload, screenshot, api,
  detail, rootId, cases, reads, writes, errors }) {
  const planDrawer = "[...document.querySelectorAll('.ant-drawer-open')].find(e=>e.querySelector('.ant-drawer-title')?.textContent==='逐图方案确认')";
  const editorDrawer = "[...document.querySelectorAll('.ant-drawer-open')].find(e=>e.querySelector('.ant-drawer-title')?.textContent==='编辑图中文字')";
  const resultScope = "document.querySelector('.set-results')";
  const whiteCard = "[...document.querySelectorAll('.set-generated-card')].find(e=>e.querySelector('.ant-card-head-title')?.textContent.includes('白底'))";
  const modal = "[...document.querySelectorAll('.ant-modal')].find(e=>e.getClientRects().length)";
  const plans = () => api(`/api/image-sets/${rootId}/plans?language=zh`);
  const rounds = () => api(`/api/image-sets/${rootId}/generations`);
  const round = id => api(`/api/image-sets/${rootId}/generations/${id}`);
  async function fill(selector, text) {
    await waitFor(() => evaluate(`!!document.querySelector(${JSON.stringify(selector)})&&!document.querySelector(${JSON.stringify(selector)}).disabled`), `field ${selector}`);
    await evaluate(`(() => {const e=document.querySelector(${JSON.stringify(selector)});e.scrollIntoView({block:'center'});e.focus();e.select();})()`);
    if (text) await cdp("Input.insertText", { text });
    else { await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Backspace", code: "Backspace", windowsVirtualKeyCode: 8 });
      await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Backspace", code: "Backspace", windowsVirtualKeyCode: 8 }); }
    await waitFor(() => evaluate(`document.querySelector(${JSON.stringify(selector)}).value===${JSON.stringify(text)}`), `typed ${selector}`);
  }
  async function openPlan() {
    await click("预览生成方案");
    await waitFor(() => evaluate("!!document.querySelector('#plan-purpose-selling-1')&&!document.querySelector('#plan-purpose-selling-1').disabled"), "plan ready");
  }
  async function closeDrawer(scope) {
    await click("返回修改", scope);
    await waitFor(() => evaluate(`!(${scope})`), "drawer closed");
  }
  async function closeEditor() {
    await click("返回修改", editorDrawer);
    await waitFor(() => evaluate(`!(${editorDrawer})`), "composition closed");
  }
  async function confirm() {
    await click("确认并生成 2 张", planDrawer);
    await click("确认并开始生成", modal);
  }
  const current = await detail();
  const draft = structuredClone(current.draft);
  draft.groups = { main: true, detail: false };
  for (const [kind, value] of Object.entries(draft.types)) { value.enabled = ["selling", "white"].includes(kind); value.count = 1; }
  draft.sizes.main = { width: 800, height: 800, ratio: "1:1", locked: true };
  await api(`/api/image-sets/${rootId}`, { draft, expected_row_version: current.row_version, title: current.title }, "PATCH");
  await reload(); await openPlan();
  await click("AI 策划套图", planDrawer);
  const candidate = await waitFor(async () => (await api(`/api/image-sets/${rootId}/plans/history?language=zh`)).find(item => item.source === "ai"), "AI layout candidate", 45000);
  assert(candidate.document.items.every(item => item.layout && item.layout_origin === "ai"));
  const latest = await detail();
  await api(`/api/image-sets/${rootId}/plan-selection`, { expected_row_version: latest.row_version,
    expected_plan_id: (await plans()).version?.id ?? null, selected_version_id: candidate.id }, "POST");
  await reload(); await openPlan();
  await fill("#plan-copy-white-1", "");
  await screenshot("01-plan-with-layout");
  cases.push("same-planning-request-includes-layout-and-empty-copy-edit");

  await delivery("pause");
  await evaluate(`(() => {window.__generationFetch=window.fetch.bind(window);let lost=false;window.fetch=async(url,init={})=>{
    const response=await window.__generationFetch(url,init);if(!lost&&init.method==='POST'&&String(url).endsWith('/generations')&&response.ok){
      lost=true;await response.clone().arrayBuffer();throw new TypeError('synthetic lost accepted generation response');}return response;};})()`);
  await confirm();
  await waitFor(() => evaluate("!!sessionStorage.getItem('productflow.image-set.pending')"), "unknown admission receipt");
  const first = await waitFor(async () => (await rounds())[0], "first accepted round");
  assert.equal((await round(first.id)).items.length, 2);
  await evaluate("window.fetch=window.__generationFetch");
  await click("核验上次提交", planDrawer);
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')"), "original admission resolved");
  assert.equal((await rounds()).length, 1);
  await closeDrawer(planDrawer);
  await fill("#set-info-name", "生成期间保存的下一稿");
  await click("保存草稿");
  await waitFor(async () => (await detail()).draft.info.name === "生成期间保存的下一稿", "next draft saved while queued");
  assert((await round(first.id)).items.every(item => item.operation.state === "queued"));
  async function clickSidebarLink(label, pathname) {
    await waitFor(() => evaluate(`(() => {const link=[...document.querySelectorAll('#global-navigation a')].find(e=>
      e.textContent.replace(/\\s+/g,'')===${JSON.stringify(label)}&&e.getClientRects().length);if(!link)return false;
      link.scrollIntoView({block:'center'});link.click();return true;})()`), `click sidebar ${label}`);
    await waitFor(() => evaluate(`location.pathname===${JSON.stringify(pathname)}`), `navigate to ${pathname}`);
  }
  await clickSidebarLink("商品列表", "/products");
  const readsBeforeNavigation = reads.length;
  await clickSidebarLink("商品套图", "/product-images");
  await waitFor(() => evaluate(`(() => {const url=new URL(location.href);return url.pathname==='/product-images'&&url.searchParams.get('set')===${JSON.stringify(rootId)};})()`), "restore active image set route");
  await waitFor(() => evaluate("!!document.querySelector('.set-round-select')&&!!document.querySelector('.set-workbench-progress')"), "restore generation panel");
  await waitFor(() => {
    const paths = new Set(reads.slice(readsBeforeNavigation).filter(item => item.method === "GET").map(item => new URL(item.url).pathname));
    return paths.has(`/api/image-sets/${rootId}`) && paths.has(`/api/image-sets/${rootId}/generations`)
      && paths.has(`/api/image-sets/${rootId}/generations/active`);
  }, "restore image set generation queries");
  cases.push("sidebar-navigation-preserves-active-set-and-generation-panel");
  await openPlan();
  assert.equal(await evaluate(`(() => {const root=${planDrawer};return [...root.querySelectorAll('button')].find(e=>e.textContent.includes('确认并生成'))?.disabled;})()`), true);
  await closeDrawer(planDrawer);
  await screenshot("02-queued-next-draft");
  cases.push("lost-admission-resolved-once-next-draft-editable-new-whole-round-blocked");

  await click("取消本轮", resultScope); await click("取消本轮", modal);
  await waitFor(async () => (await round(first.id)).state === "cancelled", "whole round cancelled");
  await openPlan(); await fill("#plan-purpose-selling-1", "下一稿已核对用途");
  await click("保存方案", planDrawer);
  await waitFor(async () => (await plans()).version.document.items.find(item => item.kind === "selling").purpose.text === "下一稿已核对用途", "updated current plan");
  await confirm();
  await waitFor(() => evaluate("document.body.innerText.includes('策划所依据的商品信息、原图或尺寸已变化')"), "stale AI evidence rejected");
  assert.equal((await rounds()).length, 1);
  await delivery("resume");
  await click("重新策划新版本", planDrawer);
  const nextCandidate = await waitFor(async () => (await api(`/api/image-sets/${rootId}/plans/history?language=zh`)).find(
    item => item.source === "ai" && item.id !== candidate.id), "new plan for changed inputs", 45000);
  const nextRoot = await detail();
  await api(`/api/image-sets/${rootId}/plan-selection`, { expected_row_version: nextRoot.row_version,
    expected_plan_id: (await plans()).version.id, selected_version_id: nextCandidate.id }, "POST");
  await reload(); await openPlan(); await fill("#plan-copy-white-1", ""); await confirm();
  const second = await waitFor(async () => (await rounds()).find(item => item.id !== first.id), "second explicitly accepted round");
  const completed = await waitFor(async () => { const value = await round(second.id); return value.items.every(item => item.composite) && value; }, "automatic flattened composites", 60000);
  assert.equal(completed.items.find(item => item.kind === "white").composite.copy, "");
  assert((await round(first.id)).items.every(item => !item.composite && item.operation.state === "cancelled"));
  await waitFor(() => evaluate("document.querySelectorAll('.set-generated-card img').length===2&&[...document.querySelectorAll('.set-generated-card img')].every(e=>e.naturalWidth===800)"), "saved image previews");
  await screenshot("03-generated-composites");
  cases.push("cancelled-round-no-model-output-stale-plan-rejected-new-plan-and-round-auto-compose");

  const white = completed.items.find(item => item.kind === "white");
  const imagePosts = () => writes.filter(item => item.method === "POST" && item.url.endsWith("/generations")).length;
  const beforeEdits = imagePosts();
  await click("编辑文案与排版", whiteCard);
  await waitFor(() => evaluate("!!document.querySelector('#composition-copy')"), "overlay editor");
  assert.equal(await evaluate("document.querySelector('#composition-copy').value"), "");
  await fill("#composition-copy", "可以修改的图中文字");
  await fill("#composition-layout-font_size", "40");
  await evaluate("document.querySelector('.set-overlay-handle').focus()");
  const initialX = Number(await evaluate("document.querySelector('#composition-layout-x').value"));
  await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39, modifiers: 8 });
  await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39, modifiers: 8 });
  assert.equal(Number(await evaluate("document.querySelector('#composition-layout-x').value")), initialX + 10);
  const handle = await evaluate(`(() => {const e=document.querySelector('.set-overlay-handle');e.scrollIntoView({block:'center'});
    const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()`);
  await cdp("Input.dispatchMouseEvent", { type: "mousePressed", x: handle.x, y: handle.y, button: "left", clickCount: 1 });
  await cdp("Input.dispatchMouseEvent", { type: "mouseMoved", x: handle.x + 12, y: handle.y - 12, button: "left", buttons: 1 });
  await cdp("Input.dispatchMouseEvent", { type: "mouseReleased", x: handle.x + 12, y: handle.y - 12, button: "left", clickCount: 1 });
  await waitFor(async () => Number(await evaluate("document.querySelector('#composition-layout-x').value")) > initialX + 10,
    "mouse movement reflected in controlled position input");
  await click("更新排版预览", editorDrawer);
  await waitFor(() => evaluate("document.querySelector('.set-overlay-preview img').src.startsWith('blob:')&&document.querySelector('.set-overlay-preview img').naturalWidth===800"), "server overlay preview");
  await screenshot("04-editable-overlay");
  cases.push("wordless-base-add-copy-font-size-keyboard-and-mouse-position-server-preview");
  await fill("#composition-layout-box_height", "1");
  await click("保存并检查排版", editorDrawer);
  await waitFor(() => evaluate("document.body.innerText.includes('排版检查未通过')"), "overflow rejected without rewriting");
  assert.equal(await evaluate("document.querySelector('#composition-copy').value"), "可以修改的图中文字");
  assert.equal(await evaluate(`[...(${editorDrawer}).querySelectorAll('button')].find(e=>e.textContent.includes('确认文案并保存'))?.disabled`), true);
  await fill("#composition-layout-box_height", "160");
  cases.push("overflow-preserves-copy-and-blocks-confirmation");

  await evaluate(`(() => {window.__compositionFetch=window.fetch.bind(window);let lost=false;window.fetch=async(url,init={})=>{
    const response=await window.__compositionFetch(url,init);if(!lost&&init.method==='PATCH'&&String(url).includes('/compositions/')&&response.ok){
      lost=true;await response.clone().arrayBuffer();throw new TypeError('synthetic lost composition save');}return response;};})()`);
  await click("保存并检查排版", editorDrawer);
  await waitFor(() => evaluate("!!sessionStorage.getItem('productflow.image-set.pending')"), "unknown local save");
  await evaluate("window.fetch=window.__compositionFetch");
  await click("核验上次提交", editorDrawer);
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')"), "local save receipt resolved");
  assert.equal(await evaluate("document.querySelector('#composition-copy').value"), "可以修改的图中文字");
  await click("读取服务端排版草稿", editorDrawer); await click("完成", modal);
  await click("保存并检查排版", editorDrawer);
  await waitFor(() => evaluate(`(() => {const root=${editorDrawer};return [...root.querySelectorAll('button')].some(e=>e.textContent.includes('确认文案并保存')&&!e.disabled);})()`), "local preflight ready");
  await click("确认文案并保存新成品", editorDrawer);
  const revised = await waitFor(async () => { const item = (await round(second.id)).items.find(item => item.kind === "white");
    return item.composite?.id !== white.composite.id && item; }, "local revision saved");
  assert.equal(revised.composite.copy, "可以修改的图中文字");
  assert.equal(revised.composite.layout.font_size, 40);
  assert.equal(imagePosts(), beforeEdits);
  await closeEditor();
  assert.equal(await evaluate(`(${whiteCard}).querySelector('img').src.endsWith('/${white.composite.id}/content')`), true);
  await click("查看本轮最新成品", whiteCard);
  await waitFor(() => evaluate(`(${whiteCard}).querySelector('img').src.endsWith('/${revised.composite.id}/content')`), "explicit latest preview");
  const hashes = await evaluate(`(async()=>{const urls=${JSON.stringify([revised.composite.preview_url, revised.composite.download_url])};
    return Promise.all(urls.map(async url=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await (await fetch(url)).arrayBuffer())),b=>b.toString(16).padStart(2,'0')).join('')));})()`);
  assert.deepEqual(hashes, [revised.composite.sha256, revised.composite.sha256]);
  await screenshot("05-local-revision-selected");
  cases.push("unknown-local-save-retains-input-zero-model-new-version-explicit-selection-same-preview-download");

  await click("编辑文案与排版", whiteCard);
  await fill("#composition-copy", "");
  await click("保存并检查排版", editorDrawer);
  await waitFor(() => evaluate(`[...(${editorDrawer}).querySelectorAll('button')].some(e=>e.textContent.includes('确认文案并保存')&&!e.disabled)`), "empty copy preflight ready");
  await click("确认文案并保存新成品", editorDrawer);
  const cleared = await waitFor(async () => { const item = (await round(second.id)).items.find(item => item.kind === "white");
    return item.composite?.id !== revised.composite.id && item; }, "wordless local revision");
  assert.equal(cleared.composite.copy, "");
  assert.equal(cleared.composite.sha256, white.composite.sha256);
  assert.equal(imagePosts(), beforeEdits);
  await closeEditor();
  await click("查看本轮最新成品", whiteCard);
  cases.push("clear-copy-restores-wordless-composite-without-model-call");

  await click("成品版本", whiteCard);
  await waitFor(() => evaluate("[...document.querySelectorAll('.ant-drawer-open .ant-card')].length>=2"), "immutable version history");
  await screenshot("06-version-history");
  await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await waitFor(() => evaluate("document.querySelectorAll('.ant-drawer-open').length===0"), "history keyboard dismissal");
  await evaluate("localStorage.setItem('productflow.theme','dark')"); await reload();
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1100, height: 900, deviceScaleFactor: 1, mobile: false });
  await waitFor(() => evaluate("document.querySelectorAll('.set-generated-card img').length===2"), "reloaded history");
  assert(await evaluate("document.documentElement.scrollWidth<=window.innerWidth"));
  await screenshot("07-dark-desktop");
  cases.push("history-keyboard-desktop-resize-dark-theme-reload");
  assert.deepEqual(errors, []);
}
