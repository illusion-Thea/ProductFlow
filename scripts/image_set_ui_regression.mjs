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
const evidence = resolve(manifest.run_root, "evidence", `image-set-ui-${Date.now()}`);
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
async function api(path) {
  const response = await fetch(apiBase + path, { headers: { Cookie: cookie } });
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
const pending = new Map(), errors = [], cases = [], writes = [], responses = [], reads = [];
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

  const firstAsset = (await detail()).assets[0];
  assert.equal(firstAsset.byte_size, readFileSync(resolve(manifest.run_root, "tmp/input.png")).length);
  assert(firstAsset.processed_byte_size > 0);
  assert.equal(firstAsset.original_width, 64); assert.equal(firstAsset.original_height, 96);
  assert.equal(firstAsset.resized, false);
  const assetRoute = `/api/image-sets/${rootId}/assets`;
  const laterFile = resolve(manifest.run_root, "tmp/later.png");
  writeFileSync(laterFile, readFileSync(resolve(manifest.run_root, "tmp/input.png")));
  const assetPosts = writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length;
  await evaluate(`(() => {window.__originalFetch=window.fetch.bind(window);let lost=false;window.fetch=async(url,init={})=>{
    const response=await window.__originalFetch(url,init);
    if(!lost&&String(url)===${JSON.stringify(assetRoute)}&&init.method==='POST'&&response.ok){lost=true;throw new TypeError('fixture lost upload response');}
    return response;};})()`);
  await upload([resolve(manifest.run_root, "tmp/input.png"), laterFile]);
  await waitFor(() => evaluate("document.body.innerText.includes('核验上次提交')"), "pending upload receipt");
  assert.equal((await detail()).assets.length, 2);
  assert.equal(await evaluate("document.querySelector('.set-upload input[type=file]').disabled"), true);
  await click("核验上次提交");
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')"), "upload receipt resolved");
  await waitFor(() => evaluate("document.querySelectorAll('.set-upload-tile').length===2"), "recovered upload displayed");
  assert.equal(writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length, assetPosts + 1);
  await evaluate("window.fetch=window.__originalFetch");
  await clickLabel("继续上传 later.png");
  await waitFor(async () => (await detail()).assets.length === 3, "only untouched file explicitly resumed");
  await waitFor(() => evaluate("!document.querySelector('.set-upload input[type=file]').disabled"), "upload queue finished");
  assert.equal(writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length, assetPosts + 2);
  assert.equal(await evaluate("!!document.querySelector('button[aria-label=\"继续上传 later.png\"]')"), false);
  cases.push("upload-metadata-unknown-pauses-resolve-resume-without-reupload");

  await clickLabel("预览图片 input.png");
  await waitFor(() => evaluate("!!document.querySelector('.product-image-upload-preview .ant-image-preview-img')"), "full-screen saved preview");
  await waitFor(() => evaluate("document.activeElement?.closest('.product-image-upload-preview')!==null&&!document.querySelector('.product-image-upload-preview')?.getAnimations({subtree:true}).some(animation=>animation.playState==='running')"), "preview focused after enter motion");
  await cdp("Page.bringToFront");
  await screenshot("uploaded-preview");
  await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await waitFor(() => evaluate("document.activeElement?.getAttribute('aria-label')==='预览图片 input.png'"), "preview keyboard close restores trigger focus");
  const beforeRemove = (await detail()).assets;
  await clickLabel("移除图片 input.png");
  await waitFor(async () => (await detail()).assets.length === 2, "direct first-image removal");
  assert.equal((await detail()).assets[0].id, beforeRemove[1].id);
  await reload();
  assert.equal(await evaluate("document.querySelector('.product-image-upload-thumb-caption').innerText.trim()"), "主图");
  assert.equal((await detail()).assets[0].id, beforeRemove[1].id);
  cases.push("saved-preview-keyboard-close-direct-delete-primary-order-reload");

  const corrupt = resolve(manifest.run_root, "tmp/corrupt.png");
  const mislabeled = resolve(manifest.run_root, "tmp/mislabeled.jpg");
  writeFileSync(corrupt, "not an image");
  writeFileSync(mislabeled, readFileSync(laterFile));
  const postsBeforeMixed = writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length;
  await upload([resolve(manifest.run_root, "tmp/input.png"), corrupt, mislabeled, laterFile]);
  await waitFor(async () => (await detail()).assets.length === 4, "valid files before and after failures saved");
  await waitFor(() => evaluate("!!document.querySelector('button[aria-label=\"重试上传 mislabeled.jpg\"]')"), "individual failures retained");
  assert.equal(writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length, postsBeforeMixed + 4);
  assert.equal(await evaluate("document.body.innerText.includes('corrupt.png')&&document.body.innerText.includes('mislabeled.jpg')"), true);
  await clickLabel("重试上传 mislabeled.jpg");
  await waitFor(() => writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length === postsBeforeMixed + 5, "only server-rejected file retried");
  await waitFor(() => evaluate("document.querySelector('button[aria-label=\"放弃上传 mislabeled.jpg\"]')?.disabled===false"), "failed retry finished");
  assert.equal((await detail()).assets.length, 4);
  await clickLabel("放弃上传 mislabeled.jpg");
  assert.equal(await evaluate("!!document.querySelector('button[aria-label=\"重试上传 corrupt.png\"]')"), true);
  assert.equal(await evaluate("!!document.querySelector('button[aria-label=\"重试上传 mislabeled.jpg\"]')"), false);
  cases.push("individual-upload-local-and-server-failures-keep-other-successes");

  const deletesBeforeClear = writes.filter(row => row.method === "DELETE" && row.url.includes(assetRoute + "/")).length;
  await evaluate(`(() => {window.__originalFetch=window.fetch.bind(window);let removed=0;window.fetch=async(url,init={})=>{
    const response=await window.__originalFetch(url,init);
    if(String(url).startsWith(${JSON.stringify(assetRoute + "/")})&&init.method==='DELETE'&&response.ok){
      removed++;
      if(removed===1)await new Promise(resolve=>{window.__clearRelease=resolve;});
      if(removed===2)throw new TypeError('fixture lost second clear response');
    }
    return response;};})()`);
  await click("清空");
  await waitFor(() => evaluate("typeof window.__clearRelease==='function'&&document.body.innerText.includes('正在清空图片')"), "clearing with retained failed file");
  assert.equal(await evaluate("document.body.innerText.includes('正在上传并处理图片')"), false);
  await evaluate("window.__clearRelease()");
  await waitFor(() => evaluate("document.body.innerText.includes('核验上次提交')"), "clear stops at unknown delete");
  assert.equal(await evaluate("document.body.innerText.includes('上传结果尚未确认')"), false);
  assert.equal((await detail()).assets.length, 2);
  assert.equal(await evaluate("document.querySelectorAll('.set-upload-tile').length"), 3);
  await click("核验上次提交");
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')&&document.querySelectorAll('.set-upload-tile').length===2"), "partial clear receipt resolved");
  await sleep(700);
  assert.equal((await detail()).assets.length, 2);
  assert.equal(writes.filter(row => row.method === "DELETE" && row.url.includes(assetRoute + "/")).length, deletesBeforeClear + 2);
  await evaluate("window.fetch=window.__originalFetch");
  await click("清空");
  await waitFor(async () => (await detail()).assets.length === 0, "explicit clear removes remaining assets");
  await waitFor(() => evaluate("!document.querySelector('.set-upload input[type=file]').disabled"), "clear finished");
  const historicPreview = await fetch(apiBase + firstAsset.preview_url, { headers: { Cookie: cookie } });
  assert.equal(historicPreview.status, 200);
  assert.equal(writes.filter(row => row.method === "DELETE" && row.url.includes(assetRoute + "/")).length, deletesBeforeClear + 4);
  assert.equal(await evaluate("!!document.querySelector('button[aria-label=\"重试上传 corrupt.png\"]')"), true);
  await clickLabel("放弃上传 corrupt.png");
  cases.push("clear-serial-partial-unknown-resolve-no-auto-continue-history-retained");

  assert.equal((await api("/api/settings/runtime")).image_set_upload_max_pixels, 80_000_000);
  assert.equal(await evaluate("document.body.innerText.includes('8000 万像素')"), true);
  const highResolutionFile = resolve(manifest.run_root, "tmp/high-resolution.png");
  await upload([highResolutionFile]);
  await waitFor(async () => (await detail()).assets.length === 1, "high-resolution original uploaded", 90000);
  const highResolutionAsset = (await detail()).assets[0];
  assert.equal(highResolutionAsset.width, 6000); assert.equal(highResolutionAsset.height, 4000);
  assert.equal(highResolutionAsset.resized, false);
  assert.equal(highResolutionAsset.byte_size, readFileSync(highResolutionFile).length);
  await waitFor(() => evaluate("!document.querySelector('.set-upload input[type=file]').disabled"), "high-resolution receipt");
  await screenshot("high-resolution-original");
  await click("清空");
  await waitFor(() => evaluate("document.querySelectorAll('.set-upload-tile').length===0&&!document.querySelector('.set-upload input[type=file]').disabled"), "high-resolution cleared");
  cases.push("24mp-original-upload-preserves-resolution");

  // Optional local user reproduction; never check a user's original photo into the repository.
  const userPhoto = resolve(manifest.run_root, "tmp/user-photo.jpg");
  if (existsSync(userPhoto)) {
    await upload([userPhoto]);
    await waitFor(async () => (await detail()).assets.length === 1, "user high-resolution JPEG", 90000);
    const photoAsset = (await detail()).assets[0];
    assert.equal(photoAsset.original_width, 4188); assert.equal(photoAsset.original_height, 4096);
    assert.equal(photoAsset.byte_size, readFileSync(userPhoto).length);
    assert(photoAsset.processed_byte_size <= 10 * 1024 * 1024);
    await waitFor(() => evaluate("!document.querySelector('.set-upload input[type=file]').disabled"), "user photo receipt");
    await screenshot("user-photo-upload");
    writeFileSync(resolve(evidence, "user-photo-result.json"), JSON.stringify(photoAsset, null, 2));
    await click("清空");
    await waitFor(() => evaluate("document.querySelectorAll('.set-upload-tile').length===0&&!document.querySelector('.set-upload input[type=file]').disabled"), "user photo cleared");
    cases.push("user-4188x4096-jpeg-backend-compression");
  }

  const largeFile = resolve(manifest.run_root, "tmp/large-original.png");
  writeFileSync(largeFile, Buffer.concat([readFileSync(laterFile), Buffer.alloc(26 * 1024 * 1024)]));
  assert(readFileSync(largeFile).length > 25 * 1024 * 1024);
  assert.equal(await evaluate("document.body.innerText.includes('25 MiB')"), false);
  const beforeLarge = writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length;
  await upload([largeFile]);
  await waitFor(() => evaluate("document.body.innerText.includes('确认压缩图片')"), "large selection confirmation");
  await click("取消", "document.querySelector('.ant-modal')");
  await sleep(400);
  assert.equal(writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length, beforeLarge);
  assert.equal((await detail()).assets.length, 0);
  await evaluate(`(() => {window.__originalFetch=window.fetch.bind(window);window.fetch=async(url,init={})=>{
    const response=await window.__originalFetch(url,init);
    if(String(url)===${JSON.stringify(assetRoute)}&&init.method==='POST'&&response.ok)
      await new Promise(resolve=>{window.__uploadRelease=resolve;});
    return response;};})()`);
  await upload([largeFile]); await click("压缩并上传");
  await waitFor(() => evaluate("typeof window.__uploadRelease==='function'&&document.body.innerText.includes('正在上传并处理图片')"), "processing overlay until actual receipt");
  assert.equal((await detail()).assets[0].byte_size, readFileSync(largeFile).length);
  assert((await detail()).assets[0].processed_byte_size <= 10 * 1024 * 1024);
  await evaluate("window.__uploadRelease();window.fetch=window.__originalFetch");
  await waitFor(() => evaluate("document.querySelectorAll('.set-upload-tile').length===1&&!document.querySelector('.set-upload input[type=file]').disabled"), "confirmed original upload complete");
  assert.equal(writes.filter(row => row.method === "POST" && row.url.endsWith(assetRoute)).length, beforeLarge + 1);
  cases.push("over-25mib-confirmation-cancel-no-post-original-bytes-processing-receipt");

  await delivery("pause");
  await click("AI 分析商品");
  await waitFor(async () => (await status()).operation?.state === "queued", "accepted analysis");
  await waitFor(() => evaluate("document.querySelector('#set-info-name').disabled"), "queued editor lock");
  assert.equal(await evaluate("document.querySelector('.set-upload input[type=file]').disabled"), true);
  assert.equal((await status()).operation.state, "queued");
  await click("取消分析后修改");
  await waitFor(() => evaluate("!document.querySelector('#set-info-name').disabled"), "cancel unlock");
  await fill("取消后重新编辑的衬衫"); await click("AI 分析商品");
  await waitFor(async () => (await status()).operation?.state === "queued", "accepted second analysis");
  await waitFor(() => evaluate("document.querySelector('#set-info-name').disabled"), "second analysis lock");
  await delivery("resume");
  await waitFor(async () => (await status()).operation?.state === "succeeded", "Redis worker result", 45000);
  await waitFor(() => evaluate("document.querySelector('#set-info-styling').value.includes('模拟分析')"), "seven-section autofill");
  assert.equal(await evaluate("document.querySelector('#set-info-name').value"), "取消后重新编辑的衬衫");
  const current = await detail();
  writeFileSync(resolve(evidence, "saved-set.json"), JSON.stringify({ id: rootId, analysis_id: current.latest_analysis_id }));
  await screenshot("desktop-light");
  const beforeRead = reads.filter(row => row.url.endsWith(`/image-sets/${rootId}`)).length;
  await sleep(2300);
  assert.equal(reads.filter(row => row.url.endsWith(`/image-sets/${rootId}`)).length, beforeRead);
  cases.push("queued-cancel-edit-reanalyse-autofill-no-history-poll");
  await click("分析依据与历史");
  await waitFor(() => evaluate("!!document.querySelector('.ant-drawer .ant-collapse-header')"), "analysis history");
  await evaluate("document.querySelector('.ant-drawer .ant-collapse-header').click()");
  await waitFor(() => evaluate("document.querySelector('.ant-drawer').innerText.includes('模拟分析仅保留用户输入')"), "provenance");
  await screenshot("analysis-history");
  await evaluate("document.querySelector('.ant-drawer-close').click()");

  await fill("冲突时保留的本地输入");
  const route = `/api/image-sets/${rootId}`;
  await evaluate(`(() => {window.__originalFetch=window.fetch.bind(window);window.fetch=(url,init={})=>{
    if(String(url)===${JSON.stringify(route)}&&init.method==='PATCH'){
      const body=JSON.parse(init.body);return window.__originalFetch(url,{...init,body:JSON.stringify({...body,expected_row_version:1})});}
    return window.__originalFetch(url,init);};})()`);
  await click("保存草稿");
  await waitFor(() => responses.some(row => row.status === 409 && row.url.endsWith(route)), "stale version 409");
  assert.equal(await evaluate("document.querySelector('#set-info-name').value"), "冲突时保留的本地输入");
  cases.push("stale-version-retains-draft");
  await evaluate("window.fetch=window.__originalFetch");
  const patchCount = writes.filter(row => row.method === "PATCH" && row.url.endsWith(route)).length;
  await evaluate(`(() => {let lost=false;window.fetch=async(url,init={})=>{
    const response=await window.__originalFetch(url,init);
    if(!lost&&String(url)===${JSON.stringify(route)}&&init.method==='PATCH'&&response.ok){lost=true;throw new TypeError('fixture lost response');}
    return response;};})()`);
  await click("保存草稿");
  await waitFor(() => evaluate("document.body.innerText.includes('核验上次提交')"), "pending receipt");
  await fill("丢失响应后继续修改的本地输入"); await reload();
  await click("核验上次提交");
  await waitFor(() => evaluate("!sessionStorage.getItem('productflow.image-set.pending')"), "recovered receipt");
  assert.equal(await evaluate("document.querySelector('#set-info-name').value"), "丢失响应后继续修改的本地输入");
  assert.equal(writes.filter(row => row.method === "PATCH" && row.url.endsWith(route)).length, patchCount + 1);
  cases.push("lost-save-reload-resolve-no-replay-preserves-new-edit");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1100, height: 900, deviceScaleFactor: 1, mobile: false });
  await evaluate("localStorage.setItem('productflow.theme','dark')"); await reload(); await screenshot("desktop-dark-1100");
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  assert.deepEqual(errors, []);
  cases.push("desktop-light-dark-resize");
  const writesBeforeRootChange = writes.length;
  await evaluate("history.pushState({},'', '/product-images');dispatchEvent(new PopStateEvent('popstate')); ");
  await waitFor(() => evaluate("document.querySelectorAll('.set-upload-tile').length===0&&!document.querySelector('.set-upload input[type=file]').disabled"), "new unsaved draft");
  await upload([largeFile]);
  await waitFor(() => evaluate("document.body.innerText.includes('确认压缩图片')"), "pending selection before root change");
  await evaluate(`history.pushState({},'', ${JSON.stringify(`/product-images?set=${rootId}`)});dispatchEvent(new PopStateEvent('popstate'));`);
  await waitFor(() => evaluate("!document.querySelector('.ant-modal')&&document.querySelectorAll('.set-upload-tile').length===1"), "saved root unmounts pending files");
  assert.equal(writes.length, writesBeforeRootChange);
  cases.push("root-key-discards-unconfirmed-local-selection");
  console.log(JSON.stringify({ passed: cases, evidence, rootId }));
} catch (error) {
  if (socket?.readyState === WebSocket.OPEN) {
    try {
      await screenshot("failure"); writeFileSync(resolve(evidence, "failure-dom.txt"), await evaluate("document.body.innerText"));
      writeFileSync(resolve(evidence, "failure-state.json"), JSON.stringify(await evaluate(`({active:document.activeElement?.outerHTML,
        previews:[...document.querySelectorAll('.product-image-upload-preview')].map(e=>({html:e.outerHTML,display:getComputedStyle(e).display,visibility:getComputedStyle(e).visibility}))})`), null, 2));
    } catch { /* parent preserves cleanup evidence */ }
  }
  throw error;
} finally {
  writeFileSync(resolve(evidence, "results.json"), JSON.stringify({ rootId, cases, errors, responses, writes, reads }, null, 2));
  if (socket?.readyState === WebSocket.OPEN) { try { await cdp("Browser.close"); } catch { /* parent Job drains descendants */ } socket.close(); }
  if (chrome.exitCode === null) await Promise.race([new Promise(done => chrome.once("exit", done)), sleep(3000)]);
}
