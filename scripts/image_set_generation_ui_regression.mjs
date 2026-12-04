import { verifyGeneration } from "./image_set_generation_ui_cases.mjs";
import { verifyResults } from "./image_set_result_ui_cases.mjs";
// Real desktop React UI, PostgreSQL and Redis; all model requests are synthetic.
// The parent verifier owns a Windows Job and controls worker pause/resume.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, mkdirSync, existsSync, renameSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { spawn } from "node:child_process";

const workspace = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const manifest = JSON.parse(readFileSync(process.env.M101_MANIFEST, "utf8"));
assert.equal(manifest.stub_only, true);
assert.equal(manifest.isolation_preflight_passed, true);
assert.equal(resolve(manifest.workspace), workspace);
assert(process.env.M102_DELIVERY_GATE);
const gate = resolve(process.env.M102_DELIVERY_GATE);
const evidence = resolve(manifest.run_root, "evidence", `image-set-generation-ui-${Date.now()}`);
mkdirSync(evidence, { recursive: true });
const privateValues = JSON.parse(readFileSync(resolve(manifest.run_root, "private.json"), "utf8"));
const apiBase = `http://127.0.0.1:${manifest.ports.api}`;
const webBase = `http://127.0.0.1:${manifest.ports.web}`;
const sleep = ms => new Promise(done => setTimeout(done, ms));
async function waitFor(check, label, timeout = 30000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) {
    assert(!existsSync(resolve(gate, "abort.json")), "verification aborted");
    const value = await check(); if (value) return value; await sleep(100);
  }
  throw new Error(`Timed out: ${label}`);
}
await waitFor(async () => {
  try { return (await (await fetch(`${apiBase}/api/verification-context`)).json()).environment_id === manifest.environment_id; }
  catch { return false; }
}, "isolated API ready");
const auth = await fetch(`${apiBase}/api/auth/verified-session`, { method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ admin_key: privateValues.admin }) });
assert.equal(auth.status, 200);
const cookie = auth.headers.get("set-cookie").split(";")[0];
async function api(path, body, method = "GET") {
  const response = await fetch(apiBase + path, { method, headers: { Cookie: cookie, "Content-Type": "application/json",
    ...(method !== "GET" ? { "Idempotency-Key": crypto.randomUUID() } : {}) },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
  assert(response.ok, `${path}: ${response.status}`); return response.json();
}
async function delivery(action) {
  const temporary = resolve(gate, `${action}-request.tmp`);
  writeFileSync(temporary, JSON.stringify({ environment_id: manifest.environment_id, action }));
  renameSync(temporary, resolve(gate, `${action}-request.json`));
  await waitFor(() => existsSync(resolve(gate, `${action}-ack.json`)), `worker ${action}`);
}
const chrome = spawn("C:/Program Files/Google/Chrome/Application/chrome.exe", ["--headless=new", "--disable-gpu",
  "--disable-background-networking", "--no-first-run", "--disable-extensions", "--disable-sync",
  "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
  "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost",
  `--remote-debugging-port=${manifest.ports.stub}`, `--user-data-dir=${resolve(evidence, "browser-profile")}`,
  "--window-size=1440,1000", "about:blank"], { windowsHide: true, stdio: "ignore" });
let socket, sequence = 0, rootId;
const pending = new Map(), errors = [], cases = [], writes = [], responses = [], reads = [], hotUpdates = [];
function cdp(method, params = {}) {
  return new Promise((ok, fail) => { const id = ++sequence; pending.set(id, { ok, fail });
    socket.send(JSON.stringify({ id, method, params })); });
}
async function evaluate(expression) {
  const result = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
  return result.result.value;
}
async function click(text, scope = "document") {
  await waitFor(() => evaluate(`(() => {const root=${scope};if(!root)return false;const el=[...root.querySelectorAll('button')].find(e=>
    e.textContent.replace(/\\s+/g,'')===${JSON.stringify(text.replace(/\s+/g, ""))}&&!e.disabled&&e.getClientRects().length);
    if(!el)return false;el.scrollIntoView({block:'center'});el.click();return true;})()`), `click ${text}`);
}
async function clickLabel(label) {
  await waitFor(() => evaluate(`(() => {const el=[...document.querySelectorAll('button')].find(e=>
    e.getAttribute('aria-label')===${JSON.stringify(label)}&&!e.disabled&&e.getClientRects().length);
    if(!el)return false;el.focus();el.scrollIntoView({block:'center'});el.click();return true;})()`), `click ${label}`);
}
async function openInfo() {
  await waitFor(() => evaluate(`!!document.querySelector('.set-config .ant-collapse-header')`), "info collapse");
  await evaluate(`(() => {const e=document.querySelector('.set-config .ant-collapse-header');if(e.getAttribute('aria-expanded')!=='true')e.click();})()`);
  await waitFor(() => evaluate("!!document.querySelector('#set-info-name')"), "info editor");
}
async function fill(value) {
  await evaluate(`(() => {const e=document.querySelector('#set-info-name');if(e.disabled)throw new Error('editor locked');
    e.focus();e.select();})()`);
  await cdp("Input.insertText", { text: value });
  await waitFor(() => evaluate(`(() => {const id=new URL(location.href).searchParams.get('set')??'new';
    return JSON.parse(sessionStorage.getItem('productflow.image-set.draft:'+id)??'null')?.draft.info.name===${JSON.stringify(value)};})()`), "persisted local edit");
}
async function reload() {
  const previous = (await cdp("Page.getFrameTree")).frameTree.frame.loaderId;
  await cdp("Page.reload");
  await waitFor(async () => (await cdp("Page.getFrameTree")).frameTree.frame.loaderId !== previous, "reload");
  await openInfo();
  await waitFor(() => evaluate("!document.querySelector('#set-info-name').disabled"), "saved editor loaded");
}
async function screenshot(name) {
  await evaluate("document.querySelector('.set-config-scroll').scrollTop=0");
  await sleep(300);
  const result = await cdp("Page.captureScreenshot", { format: "png" });
  writeFileSync(resolve(evidence, `${name}.png`), Buffer.from(result.data, "base64"));
}
async function upload(files) {
  await waitFor(() => evaluate("!!document.querySelector('.set-upload input[type=file]')&&!document.querySelector('.set-upload input[type=file]').disabled"), "upload input ready");
  const document = await cdp("DOM.getDocument");
  const input = await cdp("DOM.querySelector", { nodeId: document.root.nodeId, selector: ".set-upload input[type=file]" });
  await cdp("DOM.setFileInputFiles", { nodeId: input.nodeId, files });
}
const detail = () => api(`/api/image-sets/${rootId}`);
const status = () => api(`/api/image-sets/${rootId}/status`);
try {
  const target = await waitFor(async () => {
    try { return (await (await fetch(`http://127.0.0.1:${manifest.ports.stub}/json/list`)).json()).find(row => row.type === "page"); }
    catch { return null; }
  }, "owned browser");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
  socket.onclose = () => {
    for (const request of pending.values()) request.fail(new Error("owned browser connection closed"));
    pending.clear();
  };
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) { const request = pending.get(message.id); pending.delete(message.id);
      if (message.error) request?.fail(new Error(JSON.stringify(message.error))); else request?.ok(message.result); }
    else if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.text);
    else if (message.method === "Network.webSocketFrameReceived") {
      try {
        const frame = JSON.parse(message.params.response.payloadData);
        if (["update", "full-reload"].includes(frame.type)) hotUpdates.push({ type: frame.type, at: Date.now() });
      } catch { /* Non-Vite websocket frames do not affect this source-freeze check. */ }
    }
    else if (message.method === "Network.responseReceived" && message.params.response.status >= 400)
      responses.push({ url: message.params.response.url, status: message.params.response.status });
    else if (message.method === "Network.requestWillBeSent") {
      const request = message.params.request;
      if (request.url.includes("/api/image-sets")) (request.method === "GET" ? reads : writes).push({ url: request.url, method: request.method,
        draftName: request.headers["Content-Type"]?.includes("json") && request.postData ? JSON.parse(request.postData).draft?.info?.name : undefined });
    }
  };
  await cdp("Page.enable"); await cdp("Runtime.enable"); await cdp("Network.enable");
  await cdp("Emulation.setFocusEmulationEnabled", { enabled: true });
  await cdp("Network.setCookie", { name: manifest.cookie_name, value: cookie.slice(cookie.indexOf("=") + 1), url: webBase, path: "/", httpOnly: true });
  await cdp("Page.navigate", { url: `${webBase}/product-images` }); await openInfo();
  await fill("浏览器验收：紫色衬衫"); await click("保存草稿");
  rootId = await waitFor(() => evaluate("new URL(location.href).searchParams.get('set')"), "saved root");
  await upload([resolve(manifest.run_root, "tmp/input.png")]);
  await waitFor(async () => (await detail()).assets.length === 1, "saved upload");
  await reload();
  assert.equal(await evaluate("document.querySelector('#set-info-name').value"), "浏览器验收：紫色衬衫");
  await waitFor(() => evaluate("!!document.querySelector('.set-config img')?.naturalWidth"), "saved preview");
  cases.push("save-upload-reload");

  await verifyGeneration({ evaluate, cdp, waitFor, click, delivery, reload, screenshot, api,
    detail, status, rootId, cases, reads, writes, errors });
  await verifyResults({ evaluate, cdp, waitFor, click, delivery, reload, screenshot, api,
    detail, rootId, cases, writes, errors, webBase });
  assert.deepEqual(hotUpdates, [], "source changed during browser acceptance; freeze source and rerun");
  console.log(JSON.stringify({ passed: cases, evidence, rootId }));
} catch (error) {
  writeFileSync(resolve(evidence, "failure.json"), JSON.stringify({ message: error.message, stack: error.stack }, null, 2));
  if (socket?.readyState === WebSocket.OPEN) {
    try {
      await screenshot("failure"); writeFileSync(resolve(evidence, "failure-dom.txt"), await evaluate("document.body.innerText"));
      writeFileSync(resolve(evidence, "failure-state.json"), JSON.stringify(await evaluate(`(() => {
        const input=document.querySelector('#plan-copy-selling-1');
        let fiber=input?.[Object.keys(input).find(key=>key.startsWith('__reactFiber'))];
        while(fiber&&fiber.type?.name!=='ImageSetWorkbench')fiber=fiber.return;
        const observers=[];for(let hook=fiber?.memoizedState;hook;hook=hook.next){
          const value=hook.memoizedState;if(value?.getCurrentResult){const state=value.getCurrentResult();
            observers.push({kind:value.constructor.name,status:state.status,isPending:state.isPending,fetchStatus:state.fetchStatus});}}
        return {active:document.activeElement?.tagName,visibility:document.visibilityState,focused:document.hasFocus(),observers,
          pending:!!sessionStorage.getItem('productflow.image-set.pending'),
          planInputs:[...document.querySelectorAll('#plan-copy-selling-1')].map(e=>({disabled:e.disabled,visible:!!e.getClientRects().length})),
          alerts:[...document.querySelectorAll('.ant-alert')].map(e=>e.innerText)};})()`), null, 2));
    } catch { /* parent preserves cleanup evidence */ }
  }
  throw error;
} finally {
  writeFileSync(resolve(evidence, "results.json"), JSON.stringify({ rootId, cases, errors, responses, hotUpdates, writes, reads }, null, 2));
  if (socket?.readyState === WebSocket.OPEN) { try { await cdp("Browser.close"); } catch { /* parent Job drains descendants */ } socket.close(); }
  if (chrome.exitCode === null) await Promise.race([new Promise(done => chrome.once("exit", done)), sleep(3000)]);
}
