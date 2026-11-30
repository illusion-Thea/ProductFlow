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
assert(process.env.M102_DELIVERY_GATE, "Run via verify_m101.py m103-ui so delivery is controlled outside the guarded browser");
const deliveryGate = resolve(process.env.M102_DELIVERY_GATE);
assert(!relative(resolve(manifest.run_root, "evidence"), deliveryGate).startsWith(".."));
const evidence = resolve(manifest.run_root, "evidence", `m103-ui-${Date.now()}`);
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
  cacheDir: resolve(manifest.run_root, "cache/vite-m103-ui"), server: { host: "127.0.0.1", port: manifest.ports.web, strictPort: true } });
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
  assert(existsSync(saved), "Run the M1-02 browser first");
  if (existsSync(saved)) taskId = JSON.parse(readFileSync(saved, "utf8")).task_id;
  await cdp("Page.navigate", { url: `${webBase}/products/${seed.product_id}?prototype=${taskId ?? "new"}` });
  await waitFor(() => evaluate(`!!${scope}?.querySelector('input')`), "prototype UI");
  await evaluate(`${scope}.open=true`);
  if (!taskId) {
    await fill("SKU", "M103-BROWSER"); await click("创建十位置任务");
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

  current = await task();
  const parent = current.composites.filter(row => row.item_id === current.slots[0].id).at(-1);
  await fill("成品历史", parent.id);
  await waitFor(() => evaluate("!!document.querySelector('[data-testid=mask-editor] img')?.naturalWidth"), "normalized base preview");
  const sourcePreview = await evaluate("document.querySelector('[data-testid=composition-panel] img').src");
  const canvas = await evaluate("(() => {const e=document.querySelector('[data-testid=mask-canvas]');e.scrollIntoView({block:'center'});const b=e.getBoundingClientRect();return {x:b.x,y:b.y,width:b.width,height:b.height};})()");
  await cdp("Input.dispatchMouseEvent", {type:"mousePressed", x:canvas.x+canvas.width*.2, y:canvas.y+canvas.height*.2, button:"left", clickCount:1});
  await cdp("Input.dispatchMouseEvent", {type:"mouseMoved", x:canvas.x+canvas.width*.4, y:canvas.y+canvas.height*.4, button:"left", buttons:1});
  await cdp("Input.dispatchMouseEvent", {type:"mouseReleased", x:canvas.x+canvas.width*.4, y:canvas.y+canvas.height*.4, button:"left", clickCount:1});
  await fill("局部修改要求", "将选区改为粉色，保留其他区域");
  await fill("选区左边距", "-1"); await click("保存并检查蒙版");
  await waitFor(() => errorResponses.some(row=>row.url.endsWith('/masks')&&row.status===422), "mask 422");
  assert.equal(await evaluate("document.querySelector('[data-testid=mask-editor] textarea').value"), "将选区改为粉色，保留其他区域");
  await fill("选区左边距", "200");
  const maskPath = `/api/prototype-tasks/${taskId}/items/${parent.item_id}/masks`;
  await evaluate(`(() => {const original=window.fetch.bind(window);window.__maskFetch=original;window.__maskWrites=0;
    window.fetch=async(url,init={})=>{if(String(url)===${JSON.stringify(maskPath)}&&init.method==='POST'&&++window.__maskWrites===1){
      const p=JSON.parse(init.body); return original(url,{...init,body:JSON.stringify({...p,expected_row_version:0})});}return original(url,init);};})()`);
  await click("保存并检查蒙版");
  await waitFor(() => evaluate("window.__maskWrites===1"), "invalid version request");
  await waitFor(() => evaluate("![...document.querySelectorAll('button')].find(b=>b.textContent==='保存并检查蒙版').disabled"), "request completed");
  // A real stale positive row version causes a transactional 409 and preserves the selection.
  await evaluate(`window.fetch=async(url,init={})=>{if(String(url)===${JSON.stringify(maskPath)}&&init.method==='POST'){
    const p=JSON.parse(init.body);return window.__maskFetch(url,{...init,body:JSON.stringify({...p,expected_row_version:1})});}return window.__maskFetch(url,init);};`);
  await click("保存并检查蒙版");
  await waitFor(() => errorResponses.some(row=>row.url.endsWith('/masks')&&row.status===409), "mask 409");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"), sourcePreview);
  cases.push({name:"mask-422-409-retain-input-and-preview",passed:true});
  await evaluate(`window.fetch=window.__maskFetch;`);
  await click("保存并检查蒙版");
  await waitFor(() => evaluate("!!document.querySelector('[data-testid=mask-confirmation]')"), "checked alpha confirmation");
  const mask = (await task()).masks.at(-1);
  assert.equal(mask.base_artifact_id,parent.base_artifact_id);
  assert.deepEqual(await counts(),before);
  await screenshot("desktop-light-mask-selection", "[data-testid=mask-editor]");
  await screenshot("desktop-light-mask-confirmation", "[data-testid=mask-confirmation]");
  cases.push({name:"real-pointer-selection-and-alpha-preflight-zero-calls",passed:true});
  // Submit a second preparation with a lost success response, then preserve later input during recovery.
  const firstMaskCount=(await task()).masks.length;
  await fill("局部修改要求", "已提交的原选区要求 A");
  await evaluate(`(() => {let once=false,lookups=0;window.fetch=async(url,init={})=>{
    if(String(url)===${JSON.stringify(maskPath)}&&init.method==='POST'&&!once){once=true;const committed=await window.__maskFetch(url,init);
      if(!committed.ok)throw new Error('fixture mask commit failed');
      return new Response(JSON.stringify({detail:'submission_unresolved'}),{status:503,headers:{'Content-Type':'application/json'}});}
    if(String(url).includes('/execution-requests/')&&++lookups===1)throw new TypeError('fixture lookup unavailable');
    return window.__maskFetch(url,init);};})()`);
  await click("保存并检查蒙版");
  await waitFor(async () => (await task()).masks.length===firstMaskCount+1, "committed preparation with lost response");
  await waitFor(() => evaluate("![...document.querySelectorAll('button')].find(b=>b.textContent==='保存并检查蒙版').disabled"), "uncertain response finished");
  await fill("局部修改要求", "后来填写的修改要求 B"); await click("保存并检查蒙版");
  await waitFor(() => evaluate("document.querySelector('[data-testid=mask-editor]').innerText.includes('上次提交已恢复')"), "original preparation recovered");
  assert.equal(await evaluate("document.querySelector('[data-testid=mask-editor] textarea').value"), "后来填写的修改要求 B");
  assert.equal((await task()).masks.length,firstMaskCount+1);
  cases.push({name:"ambiguous-preparation-keeps-new-draft",passed:true});
  await evaluate(`window.fetch=window.__maskFetch;`);
  // Explicit selection is needed to confirm a saved snapshot, including a recovered one.
  await fill("已保存蒙版", mask.id);
  await delivery("pause");
  await evaluate(`(() => {const original=window.fetch.bind(window);window.__maskPolls=[];window.fetch=async(url,init={})=>{
    const response=await original(url,init);if(String(url)===${JSON.stringify(`/api/prototype-tasks/${taskId}/status`)})
      window.__maskPolls.push({at:Date.now(),status:await response.clone().json()});return response;};})()`);
  const pollStart=reads.length;
  await click("确认蒙版并编辑底图");
  await waitFor(async () => {
    assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"),sourcePreview);
    return (await evaluate("window.__maskPolls")).filter(row=>row.status.operations.some(op=>op.purpose==='revision'&&['queued','running'].includes(op.state))).length>=3;
  },"three pending mask status polls");
  const polls=await evaluate("window.__maskPolls");
  assert(reads.slice(pollStart).filter(row=>row.url.endsWith(`/api/prototype-tasks/${taskId}`)).length<=1);
  assert(polls.every(row=>!('masks' in row.status)&&!('composites' in row.status)));
  assert.deepEqual(await counts(),before);
  await delivery("resume");
  await waitFor(async ()=>(await task()).composites.length===current.composites.length+1,"edited base and composite",60000);
  const afterTask=await task();
  const latest=afterTask.composites.find(row=>!current.composites.some(old=>old.id===row.id));
  await waitFor(()=>evaluate(`!!document.querySelector('option[value="${latest.id}"]')`),"automatic history refresh");
  assert.equal(await evaluate("document.querySelector('[data-testid=composition-panel] img').src"),sourcePreview);
  assert.equal(latest.parent_composite_id,parent.id);assert.notEqual(latest.base_artifact_id,parent.base_artifact_id);
  assert.equal(latest.text_layer_version_id,parent.text_layer_version_id);assert.equal(latest.layout_version_id,parent.layout_version_id);
  assert.deepEqual(afterTask.composites.filter(row=>row.id!==latest.id),current.composites);
  const after=await counts();assert.equal(after.calls.length,before.calls.length+1);assert.equal(after.requests.length,before.requests.length+1);
  assert.equal(after.image_reserved_count,before.image_reserved_count+1);
  writeFileSync(resolve(evidence,"mask-evidence.json"),JSON.stringify({before,after,parent,latest,polls,reads:reads.slice(pollStart)},null,2));
  cases.push({name:"single-mask-request-original-layers-and-polling-history",passed:true});
  await fill("成品历史",latest.id);
  await waitFor(()=>evaluate("!!document.querySelector('[data-testid=mask-comparison]')"),"pixel comparison");
  await screenshot("desktop-light-mask-result","[data-testid=mask-editor]");
  await cdp("Browser.setDownloadBehavior",{behavior:"allow",downloadPath:evidence});
  await evaluate("document.querySelector('[data-testid=composition-panel] a[download]').click()");
  const download=resolve(evidence,`composite-${latest.id}.png`);await waitFor(()=>existsSync(download),"new browser download");
  assert.equal(createHash('sha256').update(readFileSync(download)).digest('hex'),latest.sha256);
  await reload();await waitFor(()=>evaluate("!!document.querySelector('[data-testid=composition-panel] img')?.complete"),"history after reload");
  await fill("成品历史",parent.id);
  await waitFor(()=>evaluate(`document.querySelector('[data-testid=composition-panel] a[download]').href.endsWith(${JSON.stringify(parent.download_url)})`),"selected old download");
  await evaluate("document.querySelector('[data-testid=composition-panel] a[download]').click()");
  const oldDownload=resolve(evidence,`composite-${parent.id}.png`);await waitFor(()=>existsSync(oldDownload),"old browser download");
  assert.equal(createHash('sha256').update(readFileSync(oldDownload)).digest('hex'),parent.sha256);
  cases.push({name:"new-and-historical-immutable-downloads",passed:true});
  await cdp("Emulation.setEmulatedMedia",{features:[{name:"prefers-color-scheme",value:"dark"}]});
  await waitFor(()=>evaluate("document.documentElement.classList.contains('dark')"),"desktop dark");
  await screenshot("desktop-dark-mask-editor","[data-testid=mask-editor]");
  assert(await evaluate("document.documentElement.scrollWidth<=innerWidth+1"));
  cases.push({name:"desktop-dark-mask-no-overflow",passed:true});
  assert.equal(errors.length,0);
} catch (error) {
  cases.push({name:"browser-flow",passed:false,error:error.stack});
  if(socket?.readyState===WebSocket.OPEN)await screenshot("failure","[data-testid=mask-editor]");
  process.exitCode=1;
} finally {
  writeFileSync(resolve(evidence,"results.json"),JSON.stringify({environment_id:manifest.environment_id,task_id:taskId,cases,writes,reads,errorResponses,errors},null,2));
  socket?.close();if(chrome.exitCode===null)chrome.kill();await server.close();
}
console.log(JSON.stringify({evidence,cases},null,2));
