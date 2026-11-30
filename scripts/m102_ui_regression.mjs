// Real React + isolated PostgreSQL/Redis workers, with immutable evidence per run.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, mkdirSync, existsSync, renameSync } from "node:fs";
import { resolve, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { createServer } from "../web/node_modules/vite/dist/node/index.js";

const workspace = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = JSON.parse(readFileSync(process.env.M101_MANIFEST, "utf8"));
assert.equal(manifest.stub_only, true);
assert.equal(manifest.isolation_preflight_passed, true);
assert.equal(resolve(manifest.workspace), workspace);
assert(process.env.M102_DELIVERY_GATE, "Run via verify_m101.py m102-ui so delivery is controlled outside the guarded browser");
const deliveryGate = resolve(process.env.M102_DELIVERY_GATE);
assert(!relative(resolve(manifest.run_root, "evidence"), deliveryGate).startsWith(".."));
const evidence = resolve(manifest.run_root, "evidence", `m102-ui-${Date.now()}`);
assert(!relative(resolve(manifest.run_root), evidence).startsWith(".."));
mkdirSync(evidence, { recursive: true });
const seed = JSON.parse(readFileSync(resolve(manifest.run_root, "evidence/seed.json"), "utf8"));
const privateValues = JSON.parse(readFileSync(resolve(manifest.run_root, "private.json"), "utf8"));
const apiBase = `http://127.0.0.1:${manifest.ports.api}`;
const webBase = `http://127.0.0.1:${manifest.ports.web}`;
assert.equal((await (await fetch(`${apiBase}/api/verification-context`)).json()).environment_id, manifest.environment_id);
const auth = await fetch(`${apiBase}/api/auth/session`, { method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ admin_key: privateValues.admin }) });
assert.equal(auth.status, 200);
const cookie = auth.headers.get("set-cookie").split(";")[0];
async function api(path) {
  const response = await fetch(apiBase + path, { headers: { Cookie: cookie } });
  assert(response.ok, `${path}: ${response.status}`);
  return response.json();
}
const server = await createServer({ root: resolve(workspace, "web"), configFile: resolve(workspace, "web/vite.config.ts"),
  cacheDir: resolve(manifest.run_root, "cache/vite-m102-ui"), server: { host: "127.0.0.1", port: manifest.ports.web, strictPort: true } });
await server.listen();
const chrome = spawn("C:/Program Files/Google/Chrome/Application/chrome.exe", ["--headless=new", "--disable-gpu", "--disable-background-networking",
  "--no-first-run", "--disable-extensions", "--disable-sync", "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost",
  `--remote-debugging-port=${manifest.ports.stub}`, `--user-data-dir=${resolve(evidence, "browser-profile")}`,
  "--window-size=1440,1000", "about:blank"], { windowsHide: true, stdio: "ignore" });
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
async function waitFor(check, label, timeout = 30000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) {
    assert(!existsSync(resolve(deliveryGate, "abort.json")), "outer runner aborted browser verification");
    const value = await check(); if (value) return value; await sleep(100);
  }
  throw new Error(`Timed out: ${label}`);
}
async function delivery(action) {
  const temporary = resolve(deliveryGate, `${action}-request.tmp`);
  writeFileSync(temporary, JSON.stringify({ environment_id: manifest.environment_id, action }));
  renameSync(temporary, resolve(deliveryGate, `${action}-request.json`));
  const acknowledgement = resolve(deliveryGate, `${action}-ack.json`);
  await waitFor(() => existsSync(acknowledgement), `outer runner ${action}`);
  const value = JSON.parse(readFileSync(acknowledgement, "utf8"));
  assert.equal(value.environment_id, manifest.environment_id); assert.equal(value.action, action);
}
let socket;
let sequence = 0;
const pending = new Map();
const errors = [];
const cases = [];
const writes = [];
const reads = [];
const errorResponses = [];
function cdp(method, params = {}) {
  return new Promise((ok, fail) => { const id = ++sequence; pending.set(id, { ok, fail }); socket.send(JSON.stringify({ id, method, params })); });
}
async function evaluate(expression) {
  const result = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
  return result.result.value;
}
async function reload() {
  const previous = (await cdp("Page.getFrameTree")).frameTree.frame.loaderId;
  await cdp("Page.reload");
  await waitFor(async () => (await cdp("Page.getFrameTree")).frameTree.frame.loaderId !== previous, "new document loaded");
}
const scope = "document.querySelector('[data-testid=prototype-panel]')";
async function click(text) {
  await waitFor(() => evaluate(`(() => { const el=[...${scope}.querySelectorAll('button')].find(e=>e.textContent.trim()===${JSON.stringify(text)}&&!e.disabled&&e.getClientRects().length);
    if(!el)return false;el.scrollIntoView({block:'center'});el.click();return true;})()`), `click ${text}`);
}
async function fill(label, value) {
  await evaluate(`(() => { const label=[...${scope}.querySelectorAll('label')].find(e=>e.childNodes[0]?.textContent.trim()===${JSON.stringify(label)});
    const input=label?.querySelector('input,textarea,select'); if(!input)throw new Error('missing label '+${JSON.stringify(label)});
    const prototype=input.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:input.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(prototype,'value').set.call(input,${JSON.stringify(value)});
    input.dispatchEvent(new Event(input.tagName==='SELECT'?'change':'input',{bubbles:true})); })()`);
}
async function screenshot(name, selector = "[data-testid=composition-panel]") {
  await evaluate(`document.querySelector(${JSON.stringify(selector)})?.scrollIntoView({block:'start'})`);
  await sleep(200);
  const result = await cdp("Page.captureScreenshot", { format: "png" });
  writeFileSync(resolve(evidence, `${name}.png`), Buffer.from(result.data, "base64"));
}
let taskId;
async function task() { return api(`/api/prototype-tasks/${taskId}`); }
async function counts() {
  const current = await task();
  const operations = await Promise.all(current.operations.map(row => api(`/api/prototype-operations/${row.operation_id}`)));
  const calls = operations.flatMap(row => row.calls).map(row => row.id).sort();
  const ids = new Set(calls);
  const requests = readFileSync(resolve(manifest.run_root, "evidence/stub-requests.jsonl"), "utf8").trim().split(/\r?\n/)
    .filter(Boolean).map(row => JSON.parse(row)).filter(row => ids.has(row.call_id));
  return { calls, requests, image_reserved_count: current.image_reserved_count };
}
try {
  const target = await waitFor(async () => {
    try { return (await (await fetch(`http://127.0.0.1:${manifest.ports.stub}/json/list`)).json()).find(row => row.type === "page"); }
    catch { return null; }
  }, "owned browser");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) { const request = pending.get(message.id); pending.delete(message.id);
      if (message.error) request?.fail(new Error(JSON.stringify(message.error))); else request?.ok(message.result); }
    else if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.text);
    else if (message.method === "Network.responseReceived" && message.params.response.status >= 400) {
      errorResponses.push({ url: message.params.response.url, status: message.params.response.status });
    }
    else if (message.method === "Network.requestWillBeSent") {
      const request = message.params.request;
      if (["POST", "PATCH"].includes(request.method) && request.url.includes("/api/prototype-")) writes.push({ url: request.url, method: request.method });
      if (request.method === "GET" && request.url.includes("/api/prototype-tasks/")) reads.push({ url: request.url, at: Date.now() });
    }
  };
  await cdp("Page.enable"); await cdp("Runtime.enable"); await cdp("Network.enable");
  await cdp("Network.setCookie", { name: manifest.cookie_name, value: cookie.slice(cookie.indexOf("=") + 1), url: webBase, path: "/", httpOnly: true });
  await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
  const saved = resolve(manifest.run_root, "evidence/m102-browser-task.json");
  if (existsSync(saved)) taskId = JSON.parse(readFileSync(saved, "utf8")).task_id;
  const catalogScript = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: `
    window.__catalogOriginalFetch = window.fetch.bind(window);
    window.__catalogFault = { mode: 'hold', requests: 0 };
    window.fetch = async (url, init) => {
      if (String(url) === '/api/composition-templates') {
        const fault = window.__catalogFault; fault.requests++;
        if (fault.mode === 'hold') await new Promise(resolve => { fault.release = resolve; });
        if (fault.mode === 'error') return new Response(JSON.stringify({detail:'synthetic_catalog_failure'}),
          {status:503,headers:{'Content-Type':'application/json'}});
        if (fault.mode === 'empty') return new Response(JSON.stringify({items:[]}),
          {status:200,headers:{'Content-Type':'application/json'}});
      }
      return window.__catalogOriginalFetch(url, init);
    };` });
  await cdp("Page.navigate", { url: `${webBase}/products/${seed.product_id}?prototype=new` });
  await waitFor(() => evaluate(`!!${scope}?.querySelector('input') && !!window.__catalogFault?.release`), "catalog loading UI");
  await evaluate(`${scope}.open=true`);
  await fill("SKU", "模板恢复后保留草稿");
  const createDisabled = () => evaluate(`!![...${scope}.querySelectorAll('button')].find(e=>e.textContent.trim()==='创建十位置任务')?.disabled`);
  assert(await createDisabled());
  assert(await evaluate("document.querySelector('[data-testid=composition-template-status]').textContent.includes('正在加载')"));
  const catalogWrites = writes.length;
  await evaluate("window.__catalogFault.mode='error'; window.__catalogFault.release()");
  await waitFor(() => evaluate("document.querySelector('[data-testid=composition-template-status] [role=alert]')?.textContent.includes('加载失败')"), "catalog error visible");
  assert(await createDisabled());
  await evaluate("window.__catalogFault.mode='empty'"); await click("重新加载模板");
  await waitFor(() => evaluate("document.querySelector('[data-testid=composition-template-status]')?.textContent.includes('暂无可用')"), "empty catalog visible");
  assert(await createDisabled());
  await evaluate("window.__catalogFault.mode='pass'"); await click("重新加载模板");
  await waitFor(async () => !await createDisabled(), "catalog retry enables creation");
  assert.equal(await evaluate(`${scope}.querySelector('input').value`), "模板恢复后保留草稿");
  assert.equal(await evaluate("window.__catalogFault.requests"), 3);
  assert.equal(writes.length, catalogWrites, "Catalog loading/failure/retry cannot submit a task");
  cases.push({ name: "template-loading-error-empty-retry-retains-draft-without-submission", passed: true });
  await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: catalogScript.identifier });
  const catalogLoader = (await cdp("Page.getFrameTree")).frameTree.frame.loaderId;
  await cdp("Page.navigate", { url: `${webBase}/products/${seed.product_id}?prototype=${taskId ?? "new"}` });
  await waitFor(async () => (await cdp("Page.getFrameTree")).frameTree.frame.loaderId !== catalogLoader, "catalog test document replaced");
  await waitFor(() => evaluate(`!!${scope}?.querySelector('input')`), "prototype UI");
  await evaluate(`${scope}.open=true`);
  if (!taskId) {
    await fill("SKU", "M102-BROWSER"); await click("创建十位置任务");
    taskId = await waitFor(() => evaluate("new URL(location.href).searchParams.get('prototype') !== 'new' && new URL(location.href).searchParams.get('prototype')"), "created task");
    writeFileSync(saved, JSON.stringify({ task_id: taskId }));
  }
  let current = await task();
  if (!current.plans.length) { await click("准备文案预览"); await waitFor(async () => (await task()).plans.length, "text plan"); }
  current = await task();
  if (current.plans.at(-1).status !== "accepted") { await click("确认当前预览"); await waitFor(async () => (await task()).plans.at(-1).status === "accepted", "confirmed plan"); }
  current = await task();
  if (!current.slots.some(row => row.first_attempt_id)) await click("提交十位置替身生成");
  await waitFor(async () => (await task()).composites.length >= 10, "ten composites", 60000);
  await click("刷新状态");
  await waitFor(() => evaluate("!!document.querySelector('[data-testid=composition-panel] img')?.complete"), "composite preview");
  const before = await counts();
  assert.equal(before.calls.length, 11); assert.equal(before.requests.length, 11); assert.equal(before.image_reserved_count, 10);
  cases.push({ name: "ten-independent-composites", passed: true });
  await screenshot("desktop-light-original");

  const catalogPreview = await evaluate("document.querySelector('[data-testid=composition-panel] img').src");
  const existingWrites = writes.length;
  await evaluate(`window.__catalogOriginalFetch=window.fetch.bind(window); window.fetch=(url,init)=>
    String(url)==='/api/composition-templates' ? Promise.resolve(new Response(JSON.stringify({detail:'synthetic_catalog_failure'}),
      {status:503,headers:{'Content-Type':'application/json'}})) : window.__catalogOriginalFetch(url,init)`);
  await click("刷新状态");
  await waitFor(() => evaluate("!!document.querySelector('[data-testid=composition-template-status] [role=alert]')"), "existing task catalog failure");
  assert(await evaluate(`!![...${scope}.querySelectorAll('button')].find(e=>e.textContent.trim()==='创建本地编辑草稿')?.disabled`));
  assert(await evaluate(`!![...${scope}.querySelectorAll('button')].find(e=>e.textContent.trim()==='取消原型任务'&&!e.disabled)`));
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"), catalogPreview);
  assert.equal(writes.length, existingWrites);
  assert.deepEqual(await counts(), before);
  await evaluate("window.fetch=window.__catalogOriginalFetch"); await click("重新加载模板");
  await waitFor(() => evaluate(`!![...${scope}.querySelectorAll('button')].find(e=>e.textContent.trim()==='创建本地编辑草稿'&&!e.disabled)`), "existing task catalog recovery");
  cases.push({ name: "template-failure-keeps-existing-preview-and-cancel-available", passed: true });

  const previousDraft = await evaluate("document.querySelector('[data-testid=composition-editor]')?.dataset.draftId ?? ''");
  await click("创建本地编辑草稿");
  await waitFor(() => evaluate(`(() => { const editor=document.querySelector('[data-testid=composition-editor]');
    return editor?.dataset.draftId && editor.dataset.draftId!==${JSON.stringify(previousDraft)} && !editor.querySelector('textarea')?.matches(':disabled'); })()`), "new editor");
  const recoveryDraftId = await evaluate("document.querySelector('[data-testid=composition-editor]').dataset.draftId");
  const recoveryDraft = (await task()).composition_drafts.find(row => row.id === recoveryDraftId);
  const recoveryPath = `/api/prototype-tasks/${taskId}/items/${recoveryDraft.item_id}/composition-drafts/${recoveryDraftId}`;
  const initialPreview = await evaluate("document.querySelector('[data-testid=composition-panel] img').src");
  await evaluate(`(() => { const original=window.fetch.bind(window); window.__heldCatalog={releases:[],original};
    window.fetch=(url,init)=>String(url)==='/api/composition-templates'
      ? new Promise(resolve=>window.__heldCatalog.releases.push(()=>resolve(original(url,init)))) : original(url,init); })()`);
  await fill("文字块 1", "模板等待不阻塞已保存文字"); await click("保存合成草稿");
  await waitFor(() => evaluate("window.__heldCatalog.releases.length>0"), "background catalog request held");
  await waitFor(() => evaluate("!!document.querySelector('[data-testid=composition-editor] textarea:not(:disabled)') && [...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='检查字体与排版'&&!b.disabled)"), "save completes despite stalled catalog");
  assert(await evaluate("[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='保存合成草稿')?.disabled"), "unchanged saved draft needs no second save");
  assert(JSON.stringify((await task()).composition_drafts.find(row=>row.id===recoveryDraftId).copy_payload).includes("模板等待不阻塞已保存文字"));
  assert(await evaluate(`!![...${scope}.querySelectorAll('button')].find(e=>e.textContent.trim()==='取消原型任务'&&!e.disabled)`));
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"), initialPreview);
  assert.deepEqual(await counts(), before);
  await evaluate("window.fetch=window.__heldCatalog.original; window.__heldCatalog.releases.forEach(release=>release())");
  cases.push({ name: "stalled-template-refresh-does-not-lock-successful-save-or-cancel", passed: true });

  await fill("文字块 1", "错误后保留草稿"); await fill("字号（像素）", "0"); await click("保存合成草稿");
  await waitFor(() => errorResponses.some(row=>row.url.endsWith(recoveryPath) && row.status===422), "composition 422");
  await waitFor(() => evaluate(`!!${scope}.querySelector('[role=alert]')`), "composition error displayed");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor] textarea').value"), "错误后保留草稿");
  await fill("字号（像素）", "32");
  await evaluate(`(() => { const original=window.fetch.bind(window); window.__compositionOriginalFetch=original;
    window.__compositionFault={writes:0}; window.fetch=async(url,init={})=> {
      if(String(url)===${JSON.stringify(recoveryPath)} && init.method==='PATCH' && ++window.__compositionFault.writes===1) {
        const payload=JSON.parse(init.body); const headers=new Headers(init.headers); headers.set('Idempotency-Key',crypto.randomUUID());
        await original(url,{...init,headers,body:JSON.stringify({...payload,parameters:{...payload.parameters,font_size:33}})});
        const response=await original(url,init); window.__compositionFault.status=response.status; return response;
      } return original(url,init);
    }; })()`);
  await click("保存合成草稿");
  await waitFor(() => evaluate("window.__compositionFault.status===409"), "composition concurrent 409");
  await waitFor(() => evaluate("![...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='保存合成草稿')?.disabled"), "409 editor available");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor] textarea').value"), "错误后保留草稿");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"), initialPreview);
  await screenshot("composition-409-422-retains-draft", "[data-testid=composition-editor]");
  cases.push({ name: "composition-409-422-retains-editor-and-preview", passed: true });
  await evaluate(`(() => { const original=window.__compositionOriginalFetch; window.__compositionFault={writes:0,lookups:0};
    window.fetch=async(url,init={})=> {
      if(String(url)===${JSON.stringify(recoveryPath)} && init.method==='PATCH' && ++window.__compositionFault.writes===1) {
        const committed=await original(url,init); if(!committed.ok)throw new Error('fixture commit failed');
        return new Response(JSON.stringify({detail:'submission_persistence_unknown'}),{status:503,headers:{'Content-Type':'application/json'}});
      }
      if(String(url).includes('/execution-requests/') && ++window.__compositionFault.lookups===1)throw new TypeError('fixture lookup unavailable');
      return original(url,init);
    }; })()`);
  await fill("文字块 1", "已提交原文字 A"); await click("保存合成草稿");
  await waitFor(() => evaluate("window.__compositionFault.lookups===1 && ![...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='保存合成草稿')?.disabled"), "composition uncertain 503");
  await fill("文字块 1", "继续输入文字 B"); await click("保存合成草稿");
  await waitFor(() => evaluate(`${scope}.innerText.includes('上次提交已恢复')`), "composition original recovered");
  assert.equal(await evaluate("window.__compositionFault.writes"), 1);
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor] textarea').value"), "继续输入文字 B");
  assert(JSON.stringify((await task()).composition_drafts.find(row=>row.id===recoveryDraftId).copy_payload).includes("已提交原文字 A"));
  cases.push({ name: "composition-503-committed-A-retains-new-B", passed: true });
  await evaluate(`(() => { const original=window.__compositionOriginalFetch; window.__compositionFault={writes:0,lookups:0};
    window.fetch=async(url,init={})=> {
      if(String(url)===${JSON.stringify(recoveryPath)} && init.method==='PATCH' && ++window.__compositionFault.writes===1)
        return new Response(JSON.stringify({detail:'submission_unresolved'}),{status:503,headers:{'Content-Type':'application/json'}});
      if(String(url).includes('/execution-requests/'))window.__compositionFault.lookups++;
      return original(url,init);
    }; })()`);
  await fill("文字块 1", "等待恢复原文字 C"); await click("保存合成草稿");
  await waitFor(() => evaluate("window.__compositionFault.lookups===1"), "composition original intent retained");
  await reload();
  await waitFor(() => evaluate(`document.querySelector('[data-testid=composition-editor]')?.dataset.draftId===${JSON.stringify(recoveryDraftId)}`), "composition editor after reload");
  await fill("文字块 1", "刷新后继续文字 D"); await click("保存合成草稿"); await click("恢复上次提交");
  await waitFor(async () => JSON.stringify((await task()).composition_drafts.find(row=>row.id===recoveryDraftId).copy_payload).includes("等待恢复原文字 C"), "composition explicit replay");
  await waitFor(() => evaluate("![...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='正在恢复…')"), "composition recovery callback");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor]').dataset.draftId"), recoveryDraftId);
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor] textarea').value"), "刷新后继续文字 D");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"), initialPreview);
  await screenshot("composition-reload-recovery-keeps-new-draft", "[data-testid=composition-editor]");
  cases.push({ name: "composition-reload-explicit-recovery-retains-new-draft", passed: true });
  const createDraftPath = `/api/prototype-tasks/${taskId}/items/${recoveryDraft.item_id}/composition-drafts`;
  const createIntentKey = `productflow.execution:${manifest.environment_id}:composition:${recoveryDraft.item_id}:create`;
  const draftCount = (await task()).composition_drafts.length;
  await evaluate(`(() => { const original=window.fetch.bind(window); window.__draftCreateLoss={lookups:0}; window.fetch=(url,init={})=> {
    if(String(url)===${JSON.stringify(createDraftPath)} && init.method==='POST')return Promise.reject(new TypeError('fixture uncertain draft creation'));
    if(String(url).includes('/execution-requests/'))window.__draftCreateLoss.lookups++;
    return original(url,init);
  }; })()`);
  await click("创建本地编辑草稿");
  await waitFor(() => evaluate("window.__draftCreateLoss.lookups===1"), "composition create intent retained");
  const retainedCreate = await evaluate(`JSON.parse(sessionStorage.getItem(${JSON.stringify(createIntentKey)}))`);
  const draftCatalogFault = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: `(() => {
    const original=window.fetch.bind(window); window.__draftCatalogRecovery={original,writes:[]}; window.fetch=(url,init={})=> {
      if(String(url)==='/api/composition-templates')return Promise.resolve(new Response(JSON.stringify({detail:'synthetic_catalog_failure'}),{status:503,headers:{'Content-Type':'application/json'}}));
      if(String(url)===${JSON.stringify(createDraftPath)} && init.method==='POST')window.__draftCatalogRecovery.writes.push({key:new Headers(init.headers).get('Idempotency-Key'),body:JSON.parse(init.body)});
      return original(url,init);
    }; })()` });
  try {
    await reload();
    await waitFor(() => evaluate(`document.querySelector('[data-testid=composition-editor]')?.dataset.draftId===${JSON.stringify(recoveryDraftId)} && !!document.querySelector('[data-testid=composition-template-status] [role=alert]')`), "saved editor and create recovery during catalog outage");
    await fill("文字块 1", "模板故障时保留的新草稿 B");
    assert(await evaluate(`!![...${scope}.querySelectorAll('button')].find(e=>e.textContent.trim()==='创建本地编辑草稿')?.disabled`));
    await click("恢复上次提交");
    await waitFor(() => evaluate(`sessionStorage.getItem(${JSON.stringify(createIntentKey)})===null && ![...document.querySelectorAll('button')].some(b=>b.textContent.trim()==='正在恢复…')`), "create recovery callback complete without catalog");
    assert.equal((await task()).composition_drafts.length, draftCount + 1);
    assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor]').dataset.draftId"), recoveryDraftId);
    assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor] textarea').value"), "模板故障时保留的新草稿 B");
    assert.deepEqual(await evaluate("window.__draftCatalogRecovery.writes"), [{ key: retainedCreate.key, body: retainedCreate.payload }]);
    assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"), initialPreview);
    assert.deepEqual(await counts(), before);
    await screenshot("catalog-outage-retains-composition-create-recovery", "[data-testid=composition-editor]");
    await evaluate("window.fetch=window.__draftCatalogRecovery.original"); await click("重新加载模板");
    await waitFor(() => evaluate("!document.querySelector('[data-testid=composition-template-status]')"), "catalog restored after recovery");
    cases.push({ name: "composition-create-recovery-after-reload-without-catalog-keeps-editor", passed: true });
  } finally { await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: draftCatalogFault.identifier }); }

  await fill("文字块 1", "A".repeat(1000)); await click("保存合成草稿"); await click("检查字体与排版");
  await waitFor(() => evaluate(`${scope}.innerText.includes('文字超出排版区域')`), "visible overflow diagnostic");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor] textarea').value.length"), 1000);
  await screenshot("overflow-retains-draft", "[data-testid=composition-editor]");
  cases.push({ name: "overflow-retains-draft", passed: true });
  await fill("文字块 1", "验证🫨"); await click("保存合成草稿"); await click("检查字体与排版");
  await waitFor(() => evaluate(`${scope}.innerText.includes('字体缺少所需字符')`), "missing glyph diagnostic");
  cases.push({ name: "missing-glyph-explicit", passed: true });

  const originalCount = (await task()).composites.length;
  await fill("文字块 1", "本地编辑成品\n舒适日常 · café"); await fill("字号（像素）", "40");
  await fill("文字颜色", "#a02040"); await fill("边距（像素）", "40");
  await click("保存合成草稿"); await click("检查字体与排版");
  const historyExpression = `(() => { const panel=document.querySelector('[data-testid=composition-panel]');
    const label=[...panel.querySelectorAll('label')].find(e=>e.childNodes[0]?.textContent.trim()==='成品历史');
    return { ids:[...label.querySelectorAll('option')].map(e=>e.value), preview:panel.querySelector('img').src }; })()`;
  const originalHistory = await evaluate(historyExpression);
  await delivery("pause");
  await evaluate(`(() => { const original=window.fetch.bind(window); window.__compositionPollResponses=[];
    window.fetch=async(url,init={})=> { const response=await original(url,init);
      if(String(url)===${JSON.stringify(`/api/prototype-tasks/${taskId}/status`)})
        window.__compositionPollResponses.push({at:Date.now(), status:await response.clone().json()});
      return response;
    }; })()`);
  const pollStart = reads.length;
  await click("确认文字并本地合成");
  const historySamples = [];
  await waitFor(async () => {
    const observed = await evaluate(historyExpression);
    assert.deepEqual(observed, originalHistory, "pending polls retain every old version and the selected preview");
    const responses = await evaluate("window.__compositionPollResponses");
    historySamples.push({ at:Date.now(), ...observed });
    return responses.filter(row=>row.status.operations.some(operation=>
      operation.kind==='local_composition' && ['queued','running'].includes(operation.state))).length >= 3;
  }, "three real pending status polls");
  const pollReads = reads.slice(pollStart);
  const responses = await evaluate("window.__compositionPollResponses");
  const pendingResponses = responses.filter(row=>row.status.operations.some(operation=>
    operation.kind==='local_composition' && ['queued','running'].includes(operation.state)));
  assert(pendingResponses.at(-1).at - pendingResponses[0].at >= 1500, "observe sustained interval polling");
  const details = pollReads.filter(row=>row.url.endsWith(`/api/prototype-tasks/${taskId}`));
  assert(details.length <= 1, "only the submission refresh may read full history while pending");
  for (const { status } of responses) assert(!("composites" in status) && !("composition_drafts" in status));
  assert.equal((await task()).composites.length, originalCount, "delivery is held before rendering");
  await screenshot("pending-polls-retain-history");
  await delivery("resume");
  await waitFor(async () => (await task()).composites.length === originalCount + 1, "local composite");
  current = await task(); const latest = current.composites.at(-1);
  assert.equal(current.composites.length, originalCount + 1);
  assert.equal(current.composites.filter(row=>row.is_original_composite).length, 10);
  await waitFor(() => evaluate(`!!document.querySelector('[data-testid=composition-panel] option[value="${latest.id}"]')`), "new version in UI");
  const completedHistory = await evaluate(historyExpression);
  assert.deepEqual(completedHistory.ids, [...originalHistory.ids, latest.id]);
  assert.equal(completedHistory.preview, initialPreview, "completion must not replace the selected preview");
  writeFileSync(resolve(evidence, "lightweight-polling.json"), JSON.stringify({
    reads:pollReads, responses, historySamples, originalHistory, completedHistory,
    completion_reads:reads.slice(pollStart + pollReads.length), prior_composites:originalCount,
    delivery_gate:relative(resolve(manifest.run_root), deliveryGate), automatic_completion_refresh:true,
  },null,2));
  await fill("成品历史", latest.id);
  await waitFor(() => evaluate(`document.querySelector('[data-testid=composition-panel] img')?.src.endsWith(${JSON.stringify(latest.content_url)})`), "selected immutable preview");
  const after = await counts(); assert.deepEqual(after, before);
  writeFileSync(resolve(evidence, "model-call-delta.json"), JSON.stringify({ before, after, delta: 0 }, null, 2));
  await screenshot("desktop-light-edited");
  const preview = Buffer.from(await (await fetch(apiBase + latest.content_url, { headers: { Cookie: cookie } })).arrayBuffer());
  assert.equal(createHash("sha256").update(preview).digest("hex"), latest.sha256);
  writeFileSync(resolve(evidence, "composite-preview.png"), preview);
  await cdp("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: evidence });
  await evaluate("document.querySelector('[data-testid=composition-panel] a[download]').click()");
  const download = resolve(evidence, `composite-${latest.id}.png`);
  await waitFor(() => existsSync(download), "browser download");
  assert.deepEqual(readFileSync(download), preview);
  cases.push({ name: "local-edits-zero-model-and-identical-download", passed: true, composite_id: latest.id, sha256: latest.sha256 });
  cases.push({ name: "lightweight-polling-keeps-existing-history", passed: true });

  await reload();
  await waitFor(() => evaluate("!!document.querySelector('[data-testid=composition-panel] img')?.complete"), "reload composite history");
  const originalVersion = current.composites.find(row=>row.item_id===latest.item_id && row.is_original_composite);
  await fill("成品历史", originalVersion.id);
  await waitFor(() => evaluate(`document.querySelector('[data-testid=composition-panel] img')?.src.endsWith(${JSON.stringify(originalVersion.content_url)})`), "old immutable version");
  await evaluate("document.querySelector('[data-testid=composition-panel] a[download]').click()");
  const oldDownload = resolve(evidence, `composite-${originalVersion.id}.png`);
  await waitFor(() => existsSync(oldDownload), "old version browser download");
  assert.equal(createHash("sha256").update(readFileSync(oldDownload)).digest("hex"), originalVersion.sha256);
  cases.push({ name: "reload-history-downloads-selected-original-version", passed: true });
  await fill("成品历史", latest.id);

  await cdp("Emulation.setDeviceMetricsOverride", { width: 1100, height: 900, deviceScaleFactor: 1, mobile: false });
  await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "dark" }] });
  await waitFor(() => evaluate("document.documentElement.classList.contains('dark')"), "dark theme");
  await screenshot("desktop-dark-preview");
  assert(await evaluate("document.documentElement.scrollWidth <= innerWidth + 1"));
  assert.equal(await evaluate("document.documentElement.lang"), "zh-CN");
  assert.equal((await task()).draft_content_language, "zh-CN");
  const desktopPreviousDraft = await evaluate("document.querySelector('[data-testid=composition-editor]')?.dataset.draftId ?? ''");
  await click("创建本地编辑草稿");
  await waitFor(() => evaluate(`(() => { const editor=document.querySelector('[data-testid=composition-editor]');
    return editor?.dataset.draftId && editor.dataset.draftId!==${JSON.stringify(desktopPreviousDraft)} && !editor.querySelector('textarea')?.matches(':disabled'); })()`), "desktop editable draft");
  await fill("文字块 1", "桌面本地草稿"); await click("保存合成草稿"); await click("检查字体与排版");
  await waitFor(() => evaluate("![...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='确认文字并本地合成')?.disabled"), "desktop preflight ready");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-editor] textarea').value"), "桌面本地草稿");
  await screenshot("desktop-dark-editor", "[data-testid=composition-editor]");
  assert(await evaluate("document.documentElement.scrollWidth <= innerWidth + 1"));
  cases.push({ name: "desktop-dark-save-preflight-no-horizontal-overflow", passed: true });
  assert.deepEqual(await counts(), before);
  assert.equal(errors.length, 0);
} catch (error) {
  cases.push({ name: "browser-flow", passed: false, error: error.stack });
  if (socket?.readyState === WebSocket.OPEN) await screenshot("failure");
  process.exitCode = 1;
} finally {
  writeFileSync(resolve(evidence, "results.json"), JSON.stringify({ environment_id: manifest.environment_id, task_id: taskId, cases, writes, reads, errorResponses, errors }, null, 2));
  socket?.close(); if (chrome.exitCode === null) chrome.kill(); await server.close();
}
console.log(JSON.stringify({ evidence, cases }, null, 2));
