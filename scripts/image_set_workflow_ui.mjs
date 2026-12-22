// Real desktop UI + registered PostgreSQL/Redis. Providers are explicitly mock-only.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { verifyImageRecovery } from "./image_set_recovery_ui.mjs";
import { verifyRevisionRestoration } from "./image_set_revision_restore_ui.mjs";
import { verifyTenSlotRegression } from "./image_set_regression_ui.mjs";

const config = JSON.parse(process.env.PF_WORKFLOW_UI);
const contract = JSON.parse(readFileSync(process.env.PF_RUNTIME_CONTRACT, "utf8"));
assert(contract.mock_only && contract.role === "check" && contract.id === config.environment);
assert.equal(process.env.EXECUTION_STUB_ONLY, "true");
assert.equal(process.env.IMAGE_SET_REAL_REQUEST_LIMIT, "0");
const web = `http://127.0.0.1:${config.ports.web}`, apiBase = `http://127.0.0.1:${config.ports.api}`;
const sleep = ms => new Promise(done => setTimeout(done, ms));
async function wait(check, label, timeout = 30000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) { const value = await check(); if (value) return value; await sleep(100); }
  throw new Error(`Timed out: ${label}`);
}
await wait(async () => { try { return (await fetch(`${apiBase}/healthz`)).ok && (await fetch(web)).ok; } catch { return false; } }, "isolated services", 60000);
const auth = await fetch(`${apiBase}/api/auth/verified-session`, { method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ admin_key: process.env.ADMIN_ACCESS_KEY }) });
assert.equal(auth.status, 200);
const cookie = auth.headers.get("set-cookie").split(";", 1)[0];
const contextResponse = await fetch(`${apiBase}/api/image-sets/requests/context`, { headers: { Cookie: cookie } });
const environment = (await contextResponse.json()).environment;
async function api(path, payload, method = "POST") {
  const form = payload instanceof FormData;
  const response = await fetch(apiBase + path, { method: payload === undefined ? "GET" : method,
    headers: { Cookie: cookie, ...(form ? {} : { "Content-Type": "application/json" }),
      "X-Image-Set-Environment": environment, ...(payload === undefined ? {} : { "Idempotency-Key": randomUUID() }) },
    body: payload === undefined ? undefined : form ? payload : JSON.stringify(payload) });
  const value = await response.json();
  assert(response.ok, `${path}: ${response.status} ${JSON.stringify(value)}`);
  return value;
}
let root = config.disabled ? await api(`/api/image-sets/${config.fixtures.root}`)
  : await api("/api/image-sets", { title: "S5 browser isolated mock evidence" });
if (!config.disabled) {
const form = new FormData();
form.append("expected_row_version", root.row_version);
form.append("images", new Blob([readFileSync(resolve(config.root, "product.png"))], { type: "image/png" }), "product.png");
root = await api(`/api/image-sets/${root.id}/assets`, form);
}
const context = config.disabled ? await api(`/api/image-sets/${root.id}/workflow-contexts/${config.fixtures.context}`)
  : await api(`/api/image-sets/${root.id}/workflow-contexts`, { expected_row_version: root.row_version });
assert.equal(context.snapshot.items.length, 10);
const draftPath = index => `/api/image-sets/${root.id}/workflow-contexts/${context.id}/items/${context.snapshot.items[index].item_id}/draft`;
const profile = resolve(config.root, "browser-profile");
const chrome = spawn("C:/Program Files/Google/Chrome/Application/chrome.exe", ["--headless=new", "--disable-gpu", "--no-first-run",
  "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-background-timer-throttling",
  "--disable-renderer-backgrounding", "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost",
  "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--window-size=1920,1080", "about:blank"], { windowsHide: true, stdio: "ignore" });
let socket, sequence = 0, loads = 0;
const requests = new Map(), errors = [], writes = [], passed = [];
function cdp(method, params = {}) {
  return new Promise((ok, fail) => { const id = ++sequence; requests.set(id, { ok, fail }); socket.send(JSON.stringify({ id, method, params })); });
}
async function evaluate(expression) {
  const response = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (response.exceptionDetails) throw new Error(response.exceptionDetails.exception?.description ?? response.exceptionDetails.text);
  return response.result.value;
}
async function click(text, scope = "document") {
  await wait(() => evaluate(`(() => {const root=${scope};if(!root)return false; const e=[...root.querySelectorAll('button')].find(e=>e.textContent.replaceAll(' ', '')===${JSON.stringify(text.replaceAll(" ", ""))}&&!e.disabled&&!e.classList.contains('ant-btn-loading')&&e.getClientRects().length);if(!e)return false;e.focus();e.click();return true;})()`), `click ${text}`);
}
async function step(index) {
  await wait(() => evaluate(`(() => {const e=document.querySelectorAll('.set-workflow-panel .ant-steps-item')[${index}];if(!e||e.classList.contains('ant-steps-item-disabled')||document.querySelector('.set-workflow-panel .ant-spin-spinning'))return false;e.querySelector('.ant-steps-item-title').click();return true;})()`), `enabled step ${index}`);
  if (index === 1) await wait(() => evaluate("Boolean(document.querySelector('#workflow-copy'))"), "plan step content");
}
async function fill(selector, value) {
  await wait(() => evaluate(`(() => {const e=document.querySelector(${JSON.stringify(selector)});return e&&!e.disabled&&e.getClientRects().length;})()`), `editable field ${selector}`);
  await evaluate(`(() => {const e=document.querySelector(${JSON.stringify(selector)});Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(e,${JSON.stringify(value)});e.dispatchEvent(new Event('input',{bubbles:true}));})()`);
}
async function screenshot(name) {
  await sleep(200);
  const image = await cdp("Page.captureScreenshot", { format: "png" });
  writeFileSync(resolve(config.root, `${name}.png`), Buffer.from(image.data, "base64"));
}
async function readyPanel() { await wait(() => evaluate("Boolean(document.querySelector('.set-workflow-panel .set-workflow-step'))"), "loaded workflow sidebar"); }
async function navigate(url) {
  const before = loads;
  await cdp("Page.navigate", { url });
  await wait(() => loads > before, "navigation load event");
}
async function reload() {
  const before = loads;
  await cdp("Page.reload");
  await wait(() => loads > before, "reload load event");
  await readyPanel();
}
try {
  const port = await wait(() => existsSync(resolve(profile, "DevToolsActivePort")) && readFileSync(resolve(profile, "DevToolsActivePort"), "utf8").split("\n")[0], "owned debug port");
  const target = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(row => row.type === "page");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) { const pending = requests.get(message.id); requests.delete(message.id);
      if (message.error) pending?.fail(new Error(JSON.stringify(message.error))); else pending?.ok(message.result); }
    else if (message.method === "Page.loadEventFired") loads++;
    else if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.text);
    else if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error"
      && message.params.args.some(arg => typeof arg.value === "string" && arg.value.includes("same key")))
      errors.push("React duplicated sibling key");
    else if (message.method === "Network.requestWillBeSent" && message.params.request.url.includes("/api/image-sets") && message.params.request.method !== "GET")
      writes.push({ url: message.params.request.url, method: message.params.request.method });
  };
  await cdp("Page.enable"); await cdp("Runtime.enable"); await cdp("Network.enable");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1000, deviceScaleFactor: 1, mobile: false });
  await cdp("Emulation.setFocusEmulationEnabled", { enabled: true });
  const split = cookie.indexOf("=");
  await cdp("Network.setCookie", { name: cookie.slice(0, split), value: cookie.slice(split + 1), url: web, path: "/", httpOnly: true });
  await navigate(`${web}/product-images?set=${root.id}`);
  await click("单图目标工作流"); await readyPanel();
  assert.equal(await evaluate("document.querySelectorAll('.set-filmstrip-track button').length"), 10);
  passed.push(...await verifyRevisionRestoration({ api, evaluate, click, wait, step, fill, screenshot, config, writes,
    reload, navigate, readyPanel, web, cdp }));
  await navigate(`${web}/product-images?set=${root.id}`); await readyPanel();
  if (!config.disabled) {
  async function setFile(files) {
    const document = await cdp("DOM.getDocument");
    const input = await cdp("DOM.querySelector", { nodeId: document.root.nodeId, selector: ".set-workflow-panel input[type=file]" });
    assert(input.nodeId, "loaded native file input");
    await cdp("DOM.setFileInputFiles", { nodeId: input.nodeId, files });
  }
  const beforeCancel = writes.length;
  await setFile([]);
  await sleep(200); assert.equal(writes.length, beforeCancel);
  await setFile([resolve(config.root, "target.png")]);
  await wait(async () => (await api(draftPath(0))).reference_asset_id, "uploaded and bound reference");
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('本图草稿已保存')"), "upload receipt");
  await step(1);
  const long = "保留商品外形，背景使用柔和光线。\n".repeat(130);
  await fill("#workflow-prompt", long); await fill("#workflow-copy", "本地文字");
  await click("下一张", "document.querySelector('.set-workflow-panel')");
  await click("上一张", "document.querySelector('.set-workflow-panel')"); await step(1);
  assert.equal(await evaluate("document.querySelector('#workflow-prompt').value"), long);
  await reload(); await step(1);
  assert.equal(await evaluate("document.querySelector('#workflow-copy').value"), "本地文字");
  const current = await api(draftPath(0));
  await api(draftPath(0), { expected_draft_id: current.id, expected_row_version: current.row_version, copy: "服务器竞争稿" }, "PATCH");
  await click("保存本图草稿", "document.querySelector('.set-workflow-panel')");
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('服务器草稿已更新')"), "409 preserved draft");
  assert.equal(await evaluate("document.querySelector('#workflow-copy').value"), "本地文字");
  await click("核对后保存本地内容");
  await wait(async () => (await api(draftPath(0))).copy === "本地文字", "explicit conflict save");
  passed.push("ten-slots-upload-cancel-dirty-switch-reload-cas");
  await fill("#workflow-copy", "丢回执保留稿");
  await evaluate(`(() => {const original=window.fetch;let dropped=false;window.fetch=async(...args)=>{const result=await original(...args);if(!dropped&&String(args[0]).endsWith('/draft')&&args[1]?.method==='PATCH'){dropped=true;throw new TypeError('synthetic lost receipt');}return result;};})()`);
  const patchCount = writes.filter(row => row.url.endsWith("/draft") && row.method === "PATCH").length;
  await click("保存本图草稿", "document.querySelector('.set-workflow-panel')");
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('本槽提交结果尚未核验')"), "retained unknown");
  await click("下一张", "document.querySelector('.set-workflow-panel')");
  await wait(() => evaluate("[...document.querySelectorAll('.set-workflow-panel button')].some(e=>e.textContent.replaceAll(' ', '')==='选择目标图'&&!e.disabled)"), "other slot remains editable");
  await click("上一张", "document.querySelector('.set-workflow-panel')");
  await click("核验原提交", "document.querySelector('.set-workflow-panel')");
  await wait(() => evaluate("!document.querySelector('.set-workflow-panel')?.innerText.includes('本槽提交结果尚未核验')"), "resolved original key");
  assert.equal(writes.filter(row => row.url.endsWith("/draft") && row.method === "PATCH").length, patchCount + 1);
  passed.push("lost-receipt-exact-recovery-other-slot-remains-enabled");
  await step(0); await click("图解目标图", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await api(`/api/image-sets/${root.id}/workflow-contexts/${context.id}/status`)).items[0].preparation?.state === "succeeded", "mock asynchronous analysis");
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('模拟执行结果')"), "visible mock status");
  const modelWrites = writes.filter(row => row.url.endsWith("/analyses")); assert.equal(modelWrites.length, 1);
  await screenshot("wide-light");
  await step(1);
  await click("选用此方案", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await api(draftPath(0))).selected_prompt_version_id, "explicit candidate selection");
  await fill("#workflow-copy", ""); await fill("#workflow-prompt", "商品居中完整展示，柔和侧光，无宣传文字。");
  await click("保存本图草稿", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await api(draftPath(0))).copy === "", "empty copy saved");
  await click("确认方案", "document.querySelector('.set-workflow-panel')");
  await click("确认方案", "document.querySelector('[role=dialog]')");
  await wait(async () => (await api(draftPath(0))).confirmed_prompt_version_id, "exact saved version confirmation");
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('方案已确认')"), "confirmation receipt");
  await screenshot("confirmed-plan");
  await reload();
  await step(0); await setFile([resolve(config.root, "target.png")]);
  await wait(async () => (await api(draftPath(0))).confirmed_prompt_version_id === null, "replacement invalidates confirmation");
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('本图草稿已保存')"), "replacement receipt");
  const replacement = await api(draftPath(0));
  const beforeSaveHistory = await api(draftPath(0).replace(/draft$/, "prompt-versions"));
  await click("保存本图草稿", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await api(draftPath(0))).selected_prompt_version_id, "unchanged text saved for replacement");
  const resaved = await api(draftPath(0));
  assert.equal(resaved.visual_prompt, replacement.visual_prompt);
  assert.equal(resaved.copy, replacement.copy);
  assert.equal((await api(draftPath(0).replace(/draft$/, "prompt-versions"))).length, beforeSaveHistory.length + 1);
  await step(1); await click("确认方案", "document.querySelector('.set-workflow-panel')");
  await click("确认方案", "document.querySelector('[role=dialog]')");
  await wait(async () => (await api(draftPath(0))).confirmed_prompt_version_id === resaved.selected_prompt_version_id, "replacement confirmed without model");
  passed.push("replacement-unchanged-text-save-confirm-no-extra-model");
  await step(1); await fill("#workflow-copy", "我的标题"); await fill("#workflow-prompt", "无文字图片，标题“其他文案”。");
  await click("保存本图草稿", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await api(draftPath(0))).plan_warnings.length === 2, "copy conflict warnings saved");
  await click("确认方案", "document.querySelector('.set-workflow-panel')");
  await wait(() => evaluate("document.querySelector('[role=dialog]')?.innerText.includes('最终图片文字以文案字段为准')"), "visible copy conflict");
  await click("取消", "document.querySelector('[role=dialog]')");
  await wait(() => evaluate("!document.querySelector('[role=dialog]')"), "cancelled plan dialog destroyed");
  assert.equal((await api(draftPath(0))).confirmed_prompt_version_id, null);
  assert.equal(writes.filter(row => /\/(analyses|generations|generate)$/.test(row.url)).length, 1);
  passed.push("candidate-selection-empty-copy-manual-version-confirmation-reference-invalidation-visible-conflicts-zero-image-calls");
  const { verifyReferenceGeneration } = await import("./image_set_reference_generation_ui.mjs");
  passed.push(await verifyReferenceGeneration({ api, evaluate, click, wait, step, fill, screenshot,
    root, context, draftPath, setFile, config, writes, reload }));
  const { verifyReferenceRevision } = await import("./image_set_revision_ui.mjs");
  passed.push(await verifyReferenceRevision({ api, evaluate, click, wait, step, fill, screenshot,
    root, context, config, writes, reload, cdp, setFile, draftPath }));
  const { verifyResultReviews } = await import("./image_set_review_ui.mjs");
  passed.push(await verifyResultReviews({ api, evaluate, click, wait, step, fill, screenshot,
    root, context, writes, reload, cdp }));
  await fill("#workflow-prompt", long);
  await evaluate("localStorage.setItem('productflow.theme','dark')"); await reload(); await step(1); await screenshot("wide-dark-long-text");
  const geometry = await evaluate(`(() => {const panel=document.querySelector('.set-workflow-panel').getBoundingClientRect();const footer=document.querySelector('.set-workflow-panel .set-slot-controls').getBoundingClientRect();return {panelBottom:panel.bottom,footerBottom:footer.bottom,footerTop:footer.top,height:innerHeight};})()`);
  assert(geometry.footerBottom <= geometry.panelBottom && geometry.footerBottom <= geometry.height && geometry.footerTop > 0);
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1200, height: 900, deviceScaleFactor: 1, mobile: false });
  await wait(() => evaluate("Boolean(document.querySelector('.set-workbench-body.is-compact'))"), "compact desktop Drawer");
  await click("当前图片工作流"); await readyPanel(); await screenshot("compact-drawer");
  await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await wait(() => evaluate("!document.querySelector('.ant-drawer-open')"), "Escape closes Drawer");
  await wait(() => evaluate("document.activeElement?.textContent.trim()==='当前图片工作流'"), "Drawer returns keyboard focus");
  passed.push("light-dark-long-text-fixed-footer-compact-drawer-keyboard");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1000, deviceScaleFactor: 1, mobile: false });
  // Metadata-only edits reuse the immutable context and keep the browser's request ledger verifiable.
  root = await api(`/api/image-sets/${root.id}`);
  root = await api(`/api/image-sets/${root.id}`, { expected_row_version: root.row_version, draft: root.draft, title: "改标题保留工作稿" }, "PATCH");
  await reload(); await click("保存资料并开始本稿");
  await wait(() => evaluate("!document.body.innerText.includes('提交结果尚未核验')"), "context receipt resolved");
  assert.equal((await api(`/api/image-sets/${root.id}/workflow-contexts`)).length, 1);
  // More than one page of contexts: refreshing must keep the explicitly viewed old draft.
  for (let i = 0; i < 21; i++) {
    root = await api(`/api/image-sets/${root.id}`, { expected_row_version: root.row_version,
      draft: { ...root.draft, user_supplementary_input: `分页工作稿 ${i}` } }, "PATCH");
    await api(`/api/image-sets/${root.id}/workflow-contexts`, { expected_row_version: root.row_version });
  }
  await reload();
  assert.equal(await evaluate(`sessionStorage.getItem('productflow.workflow.context:${root.id}')`), context.id);
  await wait(() => evaluate("document.body.innerText.includes('当前稿的商品资料已变化')"), "old context remains visible");
  await step(1);
  assert.equal(await evaluate("document.querySelector('#workflow-prompt').value"), long);
  await click("加载更早工作稿");
  await wait(() => evaluate("![...document.querySelectorAll('button')].some(e=>e.textContent==='加载更早工作稿')"), "all history pages loaded");
  await evaluate("document.querySelector('[aria-label=选择工作稿]').focus()");
  for (const key of ["ArrowDown", "ArrowUp", "Enter"]) {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key, code: key, windowsVirtualKeyCode: { ArrowDown: 40, ArrowUp: 38, Enter: 13 }[key] });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key, code: key, windowsVirtualKeyCode: { ArrowDown: 40, ArrowUp: 38, Enter: 13 }[key] });
  }
  await wait(() => evaluate(`sessionStorage.getItem('productflow.workflow.context:${root.id}') !== '${context.id}'`), "keyboard context selection");
  passed.push("title-reuse-paginated-context-history-pinned-selection-keyboard");
  }
  await navigate(`${web}/product-images?set=${config.fixtures.root}`);
  await readyPanel();
  const fixturePath = index => `/api/image-sets/${config.fixtures.root}/workflow-contexts/${config.fixtures.context}/items/${config.fixtures.items[index]}/draft`;
  const fixtureOperation = index => api(`/api/image-sets/${config.fixtures.root}/workflow-operations/${config.fixtures.operations[index]}`);
  await click("关闭未知等待", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await fixtureOperation(0)).operation.wait_closed, "closed unknown remains recorded");
  if (!config.disabled) {
    await step(1); await fill("#workflow-copy", "未知等待关闭后的新输入");
    await click("保存本图草稿", "document.querySelector('.set-workflow-panel')");
    await wait(async () => (await api(fixturePath(0))).copy === "未知等待关闭后的新输入", "changed source saved");
    const selected = (await api(fixturePath(0))).selected_prompt_version_id;
    await step(0); await click("图解目标图", "document.querySelector('.set-workflow-panel')");
    await wait(() => evaluate("document.querySelector('[role=dialog]')?.innerText.includes('可能重复计费')"), "unknown acknowledgement");
    await click("取消", "document.querySelector('[role=dialog]')");
    await wait(() => evaluate("![...document.querySelectorAll('[role=dialog]')].some(e=>e.getClientRects().length)"), "cancelled acknowledgement closes");
    assert(!(await fixtureOperation(0)).operation.allowed_actions.includes("retry"));
    await evaluate(`(() => {const original=window.fetch;let dropped=false;window.fetch=async(...args)=>{const result=await original(...args);if(!dropped&&String(args[0]).endsWith('/analyses')){dropped=true;throw new TypeError('synthetic lost analysis receipt');}return result;};})()`);
    const before = writes.filter(row => row.url.endsWith("/analyses")).length;
    await click("图解目标图", "document.querySelector('.set-workflow-panel')");
    await click("继续", "document.querySelector('[role=dialog]')");
    await click("核验原提交", "document.querySelector('.set-workflow-panel')");
    await wait(() => evaluate("!document.querySelector('.set-workflow-panel')?.innerText.includes('本槽提交结果尚未核验')"), "lost analysis receipt resolved");
    await wait(async () => (await api(`/api/image-sets/${config.fixtures.root}/workflow-contexts/${config.fixtures.context}/status`)).items[0].preparation.state === "succeeded", "new input executed once");
    assert.equal(writes.filter(row => row.url.endsWith("/analyses")).length, before + 1);
    assert.equal((await api(fixturePath(0))).selected_prompt_version_id, selected);
    assert.equal((await fixtureOperation(0)).operation.state, "unknown");
    await click("图解目标图", "document.querySelector('.set-workflow-panel')");
    await wait(() => evaluate("document.querySelector('[role=dialog]')?.innerText.includes('可能重复计费')"), "older unknown still acknowledged after latest success");
    await click("取消", "document.querySelector('[role=dialog]')");
    passed.push("closed-unknown-current-input-single-request-receipt-history-selection-preserved");
  } else {
    assert.equal((await api("/api/image-sets/workflow-capabilities")).reference_guided_enabled, false);
    assert(await evaluate("[...document.querySelectorAll('.set-workflow-panel button')].find(e=>e.textContent.replaceAll(' ', '')==='图解目标图').disabled"));
    assert(await evaluate("[...document.querySelectorAll('button')].find(e=>e.textContent==='保存资料并开始本稿').disabled"));
  }
  await click("下一张", "document.querySelector('.set-workflow-panel')");
  await click("恢复本地保存", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await fixtureOperation(1)).operation.state === "succeeded", "zero-model local recovery");
  await step(1);
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('方案历史 · 1')"), "recovered history remains accessible");
  await click("下一张", "document.querySelector('.set-workflow-panel')");
  await click("取消操作", "document.querySelector('.set-workflow-panel')");
  await wait(async () => (await fixtureOperation(2)).operation.cancel_requested, "cancel old operation");
  await screenshot(config.disabled ? "disabled-history-recovery" : "fault-recovery");
  passed.push(config.disabled ? "feature-off-history-close-wait-local-recovery-cancel-no-model" : "local-recovery-cancel-history-preserved");
  async function readHistory(prompt) {
    await step(1);
    await wait(() => evaluate(`(() => {const header=[...document.querySelectorAll('.set-workflow-panel .ant-collapse-header')].find(e=>e.textContent.startsWith('方案历史 ·'));if(!header)return false;if(header.getAttribute('aria-expanded')==='false')header.click();return true;})()`), "open existing history panel");
    await wait(() => evaluate(`(() => {const header=document.querySelector('.set-workflow-panel .ant-collapse-panel .ant-collapse-header');if(!header||!header.getClientRects().length)return false;if(header.getAttribute('aria-expanded')==='false')header.click();return true;})()`), "open historical version");
    await wait(() => evaluate(`[...document.querySelectorAll('.set-workflow-panel .ant-collapse-panel .set-workflow-readonly')].some(e=>e.textContent===${JSON.stringify(prompt)}&&e.getClientRects().length)`), "read actual historical prompt");
    assert(await evaluate("document.querySelector('#workflow-prompt').disabled"));
    assert(await evaluate("[...document.querySelectorAll('.set-workflow-panel button')].find(e=>e.textContent==='确认方案').disabled"));
  }
  if (!config.disabled) {
    // Exercise removal via the UI, then refresh. Opening history must not complete or confirm the draft.
    await click("上一张", "document.querySelector('.set-workflow-panel')");
    const path = fixturePath(1);
    const versions = await api(path.replace(/draft$/, "prompt-versions"));
    await step(0); await click("移除目标图", "document.querySelector('.set-workflow-panel')");
    await click("保存本图草稿", "document.querySelector('.set-workflow-panel')");
    await wait(async () => (await api(path)).reference_asset_id === null, "reference removal saved");
    await reload();
    const beforeRead = await api(path);
    const savedVersions = await api(path.replace(/draft$/, "prompt-versions"));
    assert.deepEqual(savedVersions.map(({ applicable, ...version }) => version), versions.map(({ applicable, ...version }) => version));
    await readHistory(versions[0].visual_prompt);
    assert.deepEqual(await api(path), beforeRead);
    assert.deepEqual(await api(path.replace(/draft$/, "prompt-versions")), savedVersions);
    passed.push("removed-reference-save-refresh-history-readable-no-write");
  }
  const historical = config.fixtures.history;
  const originalPath = `/api/image-sets/${historical.root}/assets/${historical.original_asset}/preview`;
  const currentPath = `/api/image-sets/${historical.root}/assets/${historical.current_asset}/preview`;
  async function assertSource(path) {
    await wait(() => evaluate(`(() => {const expected=${JSON.stringify(web)}+${JSON.stringify(path)};const stage=document.querySelector('.set-image-stage img.set-stage-image');const thumbs=[...document.querySelectorAll('.set-filmstrip img')];return stage?.src===expected&&stage.complete&&stage.naturalWidth>0&&thumbs.length===10&&thumbs.every(e=>e.src===expected&&e.complete&&e.naturalWidth>0);})()`), "stage and thumbnails use the frozen asset");
  }
  async function chooseContext(direction, expected) {
    await wait(() => evaluate("document.querySelector('[aria-label=选择工作稿]')?.getAttribute('aria-expanded')==='false'"), "closed context selector");
    await evaluate("document.querySelector('[aria-label=选择工作稿]').focus()");
    for (const key of ["ArrowDown", direction, "Enter"]) {
      const event = { key, code: key, windowsVirtualKeyCode: { ArrowDown: 40, ArrowUp: 38, Enter: 13 }[key] };
      await cdp("Input.dispatchKeyEvent", { ...event, type: "keyDown" });
      await cdp("Input.dispatchKeyEvent", { ...event, type: "keyUp" });
      await wait(() => evaluate(`document.querySelector('[aria-label=选择工作稿]')?.getAttribute('aria-expanded')===${JSON.stringify(key === "Enter" ? "false" : "true")}`), "context selector keyboard state");
    }
    await wait(() => evaluate(`sessionStorage.getItem('productflow.workflow.context:${historical.root}')===${JSON.stringify(expected)}`), "selected context identity");
  }
  await navigate(`${web}/product-images?set=${historical.root}`); await readyPanel();
  await assertSource(currentPath);
  const pendingKey = "productflow.image-set.pending.v2";
  const savedPending = await evaluate(`sessionStorage.getItem('${pendingKey}')`);
  assert.deepEqual(JSON.parse(savedPending ?? "[]"), []);
  const beforeChecks = writes.length;
  async function simulatePending(raw) {
    await evaluate(`(() => {
      const raw=${JSON.stringify(raw)};
      if(raw===null)sessionStorage.removeItem('${pendingKey}');else sessionStorage.setItem('${pendingKey}',raw);
      window.dispatchEvent(new Event("productflow-image-set-intents-changed"));
    })()`);
  }
  await simulatePending("{");
  await wait(() => evaluate("document.querySelector('.set-config')?.innerText.includes('提交记录不可用')"), "damaged receipt guidance");
  assert(await evaluate("[...document.querySelectorAll('.set-config button')].find(e=>e.textContent==='保存草稿').disabled"));
  assert(!await evaluate("document.querySelector('.set-config').innerText.includes('核验上次提交')"));
  assert.equal(await evaluate(`sessionStorage.getItem('${pendingKey}')`), "{");
  const oldItem = historical.draft_path.split("/").at(-2);
  await simulatePending(JSON.stringify([{ key: await evaluate("crypto.randomUUID()"), environment: context.environment,
    route: `image_sets:${historical.root}:workflow:${historical.old_context}:${oldItem}:save`, payloadHash: "a".repeat(64),
    scope: { rootId: historical.root, contextId: historical.old_context, itemId: oldItem, group: "preparation" } }]));
  await wait(() => evaluate("document.querySelector('.set-config')?.innerText.includes('核验上次提交')"), "fallback for other context");
  await chooseContext("ArrowDown", historical.old_context); await assertSource(originalPath);
  await reload();
  await wait(() => evaluate("document.querySelector('.set-workflow-panel')?.innerText.includes('核验原提交')"), "local resolver after context reload");
  assert(!await evaluate("document.querySelector('.set-config').innerText.includes('核验上次提交')"));
  await simulatePending(savedPending);
  assert.equal(writes.length, beforeChecks);
  passed.push("damaged-receipt-blocks-writes-and-context-switch-restores-single-resolver");
  const oldDraft = await api(historical.draft_path);
  const oldVersions = await api(historical.draft_path.replace(/draft$/, "prompt-versions"));
  assert.equal(oldDraft.reference_asset_id, null);
  await readHistory(oldVersions[0].visual_prompt);
  await reload(); await readHistory(oldVersions[0].visual_prompt); await assertSource(originalPath);
  assert.deepEqual(await api(historical.draft_path), oldDraft);
  assert.deepEqual(await api(historical.draft_path.replace(/draft$/, "prompt-versions")), oldVersions);
  passed.push(config.disabled ? "disabled-removed-reference-old-history-and-frozen-original" : "readonly-removed-reference-old-history-and-frozen-original");
  // Hold context reads while the current root (B) loads; B must never stand in for the selected old context (A).
  const held = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: `(() => {const original=window.fetch;let hold=true;const pending=[];window.releaseContextReads=()=>{hold=false;pending.splice(0).forEach(run=>run());};window.fetch=(...args)=>hold&&String(args[0]).includes('/api/image-sets/${historical.root}/workflow-contexts')?new Promise((resolve,reject)=>pending.push(()=>original(...args).then(resolve,reject))):original(...args);})()` });
  const beforeLoad = loads; await cdp("Page.reload"); await wait(() => loads > beforeLoad, "held context reload");
  await wait(() => evaluate(`[...document.images].some(e=>e.src===${JSON.stringify(web + currentPath)}&&!e.closest('.set-image-stage')&&!e.closest('.set-filmstrip')&&e.naturalWidth>0)`), "current B loaded outside historical workspace");
  assert(await evaluate("!document.querySelector('.set-image-stage img.set-stage-image')&&!document.querySelector('.set-filmstrip img')"));
  await evaluate("window.releaseContextReads()"); await readyPanel(); await assertSource(originalPath);
  await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: held.identifier });
  // A late or failed image fetch must not select B or change the viewed context.
  await chooseContext("ArrowUp", historical.new_context);
  await chooseContext("ArrowDown", historical.old_context);
  await chooseContext("ArrowUp", historical.new_context); await assertSource(currentPath);
  await chooseContext("ArrowDown", historical.old_context); await assertSource(originalPath);
  await cdp("Network.setCacheDisabled", { cacheDisabled: true });
  await cdp("Network.setBlockedURLs", { urls: [web + originalPath] });
  await reload();
  await wait(() => evaluate("(() => {const image=document.querySelector('.set-image-stage img.set-stage-image');return image?.complete&&image.naturalWidth===0;})()"), "frozen original unavailable");
  assert(await evaluate(`![...document.querySelectorAll('.set-image-stage img,.set-filmstrip img')].some(e=>e.src===${JSON.stringify(web + currentPath)})`));
  await readHistory(oldVersions[0].visual_prompt);
  await screenshot(config.disabled ? "disabled-history-missing-original" : "history-missing-original");
  await cdp("Network.setBlockedURLs", { urls: [] });
  await reload(); await assertSource(originalPath);
  if (!config.disabled) {
    const latest = await api(`/api/image-sets/${historical.root}`);
    const empty = await api(`/api/image-sets/${historical.root}/assets/${historical.current_asset}`,
      { expected_row_version: latest.row_version }, "DELETE");
    assert.equal(empty.assets.length, 0);
    await reload(); await assertSource(originalPath); await readHistory(oldVersions[0].visual_prompt);
    passed.push("empty-current-assets-preserve-old-frozen-preview");
  }
  assert.deepEqual(await api(historical.draft_path), oldDraft);
  assert.deepEqual(await api(historical.draft_path.replace(/draft$/, "prompt-versions")), oldVersions);
  await screenshot(config.disabled ? "disabled-history-frozen-original" : "history-frozen-original");
  passed.push("context-loading-switching-and-image-failure-never-substitute-current-original");
  passed.push(...await verifyImageRecovery({ api, evaluate, click, wait, step, fill, screenshot, config, writes,
    reload, navigate, readyPanel, web, cdp, port }));
  if (!config.disabled) passed.push(...await verifyTenSlotRegression({ api, evaluate, click, wait, step, fill, screenshot,
    config, reload, navigate, readyPanel, web, cdp, port, environment }));
  const writesBeforeHelp = writes.length;
  for (const theme of ["light", "dark"]) {
    await evaluate(`localStorage.setItem('productflow.theme', ${JSON.stringify(theme)})`);
    await navigate(`${web}/help?page=image-set-workflow`);
    await wait(() => evaluate("document.querySelector('h1')?.textContent==='商品套图与单图工作流'"), "workflow help route");
    assert(await evaluate("document.body.innerText.includes('修改 native 成图中的文字')&&document.body.innerText.includes('AI 检查只在点击检查或重新检查时提交')"));
    assert(await evaluate("document.documentElement.scrollWidth<=window.innerWidth"));
    await screenshot(`help-${theme}`);
  }
  assert.equal(writes.length, writesBeforeHelp);
  passed.push("chinese-workflow-help-billing-review-themes-no-business-write");
  assert.deepEqual(errors, []);
  writeFileSync(resolve(config.root, "acceptance.json"), JSON.stringify({ passed, rootId: root.id, contextId: context.id, fixtures: config.fixtures, writes, errors }, null, 2));
  console.log(JSON.stringify({ passed, rootId: root.id, evidence: config.root }));
} catch (error) {
  if (socket?.readyState === WebSocket.OPEN) {
    await screenshot("failure");
    writeFileSync(resolve(config.root, "failure-dom.txt"), await evaluate("document.body.innerText"));
    writeFileSync(resolve(config.root, "failure-dom.html"), await evaluate("document.body.innerHTML"));
  }
  throw error;
} finally { socket?.close(); chrome.kill(); }
