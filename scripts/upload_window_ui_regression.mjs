// Standalone browser checks for the real upload component. No backend or model calls.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const workspace = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const web = resolve(workspace, "web");
const fixtureName = `upload-window-${process.pid}`;
const fixture = resolve(web, ".debug", fixtureName);
const runtime = resolve(workspace, ".debug", fixtureName);
const evidence = resolve(runtime, "evidence");
mkdirSync(fixture, { recursive: true });
mkdirSync(evidence, { recursive: true });
const webPort = Number(process.env.UPLOAD_UI_PORT ?? 29403);
const chromePort = Number(process.env.UPLOAD_CDP_PORT ?? 29404);
const base = `http://127.0.0.1:${webPort}`;
for (const port of [webPort, chromePort]) {
  await new Promise((ok, fail) => {
    const probe = createServer();
    probe.once("error", fail);
    probe.listen(port, "127.0.0.1", () => probe.close(ok));
  });
}
const pixel = process.env.UPLOAD_UI_IMAGE_PATH ? readFileSync(process.env.UPLOAD_UI_IMAGE_PATH)
  : Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jX1sAAAAASUVORK5CYII=", "base64");
for (let index = 1; index <= 7; index++) writeFileSync(resolve(fixture, `image-${index}.png`), pixel);
const largeImageBytes = 10 * 1024 * 1024 + 1024;
writeFileSync(resolve(fixture, "large-image.png"), Buffer.concat([pixel, Buffer.alloc(Math.max(0, largeImageBytes - pixel.length))]));
writeFileSync(resolve(fixture, "index.html"), '<html lang="zh-CN"><meta charset="UTF-8"><div id="root"></div><script type="module" src="./fixture.tsx"></script></html>');
writeFileSync(resolve(fixture, "fixture.tsx"), `
import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Button, Flex, theme } from 'antd';
import { PreferencesProvider, usePreferences } from '/src/lib/preferences';
import { AntdProvider } from '/src/components/AntdProvider';
import { ProductImageUploadPanel } from '/src/pages/product-image-set/upload/ProductImageUploadPanel';
import '/src/index.css';
function Fixture() {
  const [images, setImages] = useState(() => new URLSearchParams(location.search).has('preview')
    ? [1, 2, 3, 4].map(index => ({ id: 'seed-' + index, name: 'image-' + index + '.png', url: new URL('./image-1.png', import.meta.url).href })) : []);
  const [request, setRequest] = useState({ status: 'idle' });
  const [locked, setLocked] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [action, setAction] = useState('');
  const { token } = theme.useToken();
  const { setThemePreference } = usePreferences();
  function onFiles(files, replace) {
    setImages(previous => replace ? previous.map(image => image.id === replace
      ? { ...image, name: files[0].name } : image) : [...previous, ...files.map(file => ({
        id: crypto.randomUUID(), name: file.name,
        url: new URL('./image-1.png', import.meta.url).href,
        originalBytes: file.size, processedBytes: file.size,
      }))]);
    setAction('files');
  }
  return <main style={{ background: token.colorBgLayout, color: token.colorText, minHeight: '100vh', padding: 24 }}>
    <Flex gap="small" wrap style={{ marginBottom: 16 }}>
      <Button onClick={() => setThemePreference('light')}>测试浅色</Button>
      <Button onClick={() => setThemePreference('dark')}>测试深色</Button>
      <Button onClick={() => setRequest({ status: 'processing', fileNames: ['处理中的图片.png'] })}>测试处理中</Button>
      <Button onClick={() => setRequest({ status: 'failed', fileNames: ['替换失败.png'], replaceId: images[0]?.id, error: '测试：上传失败，旧图片保留' })}>测试失败</Button>
      <Button onClick={() => setRequest({ status: 'failed', fileNames: ['失败图片.png', '未开始图片.png'], error: '部分图片未上传', items: [{ name: '失败图片.png', error: '测试文件损坏' }, { name: '未开始图片.png' }] })}>测试逐项失败</Button>
      <Button onClick={() => setRequest({ status: 'unknown', fileNames: ['回执未知.png'] })}>测试未知</Button>
      <Button onClick={() => { setRequest({ status: 'idle' }); setLocked(false); setClearing(false); }}>测试恢复</Button>
      <Button onClick={() => setLocked(true)}>测试分析锁定</Button>
      <Button onClick={() => setClearing(true)}>测试清空中</Button>
      <Button onClick={() => setImages([])}>测试外部移除</Button>
    </Flex>
    <div style={{ maxWidth: 300, padding: 16, background: token.colorBgContainer, borderRadius: token.borderRadiusLG }}>
      <ProductImageUploadPanel images={images} onFiles={onFiles}
        onRemove={id => setImages(previous => previous.filter(image => image.id !== id))}
        onClear={() => { setImages([]); setAction('clear'); }} clearing={clearing}
        request={request} disabled={locked} disabledReason={locked ? 'AI 分析中，请先取消分析再修改图片' : undefined}
        onRetry={index => setAction(index === undefined ? 'retry' : 'retry:' + index)}
        onDiscard={index => { if (index === undefined) setRequest({ status: 'idle' }); setAction(index === undefined ? 'discard' : 'discard:' + index); }}
        onResolve={() => setAction('resolve')} />
    </div>
    <output hidden id="fixture-count">{images.length}</output><output hidden id="fixture-action">{action}</output>
    <output hidden id="fixture-names">{images.map(image => image.name).join(',')}</output>
    <output hidden id="fixture-bytes">{images.map(image => image.originalBytes ?? 0).join(',')}</output>
  </main>;
}
createRoot(document.getElementById('root')).render(<React.StrictMode><PreferencesProvider><AntdProvider><Fixture /></AntdProvider></PreferencesProvider></React.StrictMode>);
`);

const vite = spawn(process.execPath, [resolve(web, "node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", String(webPort), "--strictPort"],
  { cwd: web, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
let serverLog = "";
vite.stdout.on("data", chunk => serverLog += chunk);
vite.stderr.on("data", chunk => serverLog += chunk);
let chrome, socket, sequence = 0;
const pending = new Map(), errors = [], apiRequests = [], cases = [];
const sleep = ms => new Promise(done => setTimeout(done, ms));
async function until(check, label, timeout = 20000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const value = await check();
    if (value) return value;
    await sleep(100);
  }
  throw new Error(`Timed out: ${label}`);
}
function cdp(method, params = {}) {
  return new Promise((ok, fail) => {
    const id = ++sequence;
    const timer = setTimeout(() => { pending.delete(id); fail(new Error(`Browser command timed out: ${method}`)); }, 15000);
    pending.set(id, {
      ok: result => { clearTimeout(timer); ok(result); },
      fail: error => { clearTimeout(timer); fail(error); },
    });
    socket.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await cdp("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
  return result.result.value;
}
async function click(label) {
  await until(() => evaluate(`(() => { const button = [...document.querySelectorAll('button')].find(e => e.textContent.replace(/\\s/g, '') === ${JSON.stringify(label.replace(/\s/g, ""))} && !e.disabled && e.getClientRects().length); if (!button) return false; button.click(); return true; })()`), `button ${label}`);
}
async function files(selector, names) {
  const document = await cdp("DOM.getDocument");
  const element = await cdp("DOM.querySelector", { nodeId: document.root.nodeId, selector });
  assert(element.nodeId, `missing input ${selector}`);
  await cdp("DOM.setFileInputFiles", { nodeId: element.nodeId, files: names.map(name => resolve(fixture, name)) });
}
const count = () => evaluate("Number(document.querySelector('#fixture-count').textContent)");
async function screenshot(name) {
  await sleep(250);
  const result = await cdp("Page.captureScreenshot", { format: "png" });
  writeFileSync(resolve(evidence, `${name}.png`), Buffer.from(result.data, "base64"));
}
try {
  await until(async () => {
    if (vite.exitCode !== null) throw new Error(serverLog);
    try { return (await fetch(`${base}/.debug/${fixtureName}/index.html`)).ok; } catch { return false; }
  }, "isolated preview server");
  chrome = spawn(process.env.CHROME_PATH ?? "C:/Program Files/Google/Chrome/Application/chrome.exe", ["--headless=new", "--disable-gpu",
    "--disable-background-networking", "--no-first-run", "--disable-extensions", "--disable-sync",
    "--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=127.0.0.1;localhost",
    `--remote-debugging-port=${chromePort}`, `--user-data-dir=${resolve(runtime, "browser-profile")}`, "--window-size=1280,1100", "about:blank"],
    { windowsHide: true, stdio: "ignore" });
  const target = await until(async () => {
    try { return (await (await fetch(`http://127.0.0.1:${chromePort}/json/list`)).json()).find(item => item.type === "page"); } catch { return null; }
  }, "owned headless browser");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
  socket.onclose = () => { for (const request of pending.values()) request.fail(new Error("browser closed")); pending.clear(); };
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (message.id) {
      const request = pending.get(message.id); pending.delete(message.id);
      if (message.error) request?.fail(new Error(JSON.stringify(message.error))); else request?.ok(message.result);
    } else if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.text);
    else if (message.method === "Network.requestWillBeSent" && message.params.request.url.includes("/api/")) apiRequests.push(message.params.request.url);
  };
  await cdp("Page.enable"); await cdp("Runtime.enable"); await cdp("Network.enable");
  await cdp("Page.navigate", { url: `${base}/.debug/${fixtureName}/index.html` });
  await until(() => evaluate("!!document.querySelector('.set-upload input[type=file]')"), "upload panel");
  await click("测试浅色");
  await screenshot("empty");
  await files(".set-upload input[type=file]", ["large-image.png"]);
  await until(() => evaluate("document.body.innerText.includes('确认压缩图片')"), "large image confirmation");
  assert.equal(await count(), 0);
  await screenshot("compression-confirm");
  await click("取消");
  await until(() => evaluate("![...document.querySelectorAll('.ant-modal')].some(e => e.getClientRects().length)"), "confirmation closes after cancelling");
  assert.equal(await count(), 0);
  assert.equal(await evaluate("document.querySelector('#fixture-action').textContent"), "");
  await files(".set-upload input[type=file]", ["large-image.png"]);
  await until(() => evaluate("document.body.innerText.includes('确认压缩图片')"), "reopen confirmation");
  await click("测试分析锁定");
  await until(() => evaluate("[...document.querySelectorAll('.ant-modal button')].some(e => e.textContent.trim() === '压缩并上传' && e.disabled)"), "lock revalidation before confirmation");
  await click("取消");
  await until(() => evaluate("![...document.querySelectorAll('.ant-modal')].some(e => e.getClientRects().length)"), "blocked confirmation closes");
  assert.equal(await count(), 0);
  await click("测试恢复");
  await files(".set-upload input[type=file]", ["large-image.png"]);
  await until(() => evaluate("document.body.innerText.includes('确认压缩图片')"), "confirm original large image");
  await click("压缩并上传");
  await until(async () => await count() === 1, "large image handed off");
  await until(() => evaluate("![...document.querySelectorAll('.ant-modal')].some(e => e.getClientRects().length)"), "confirmed selection closes modal");
  assert.equal(await evaluate("Number(document.querySelector('#fixture-bytes').textContent)"), largeImageBytes);
  await click("清空");
  await until(async () => await count() === 0, "clear saved images through callback");
  cases.push("empty-layout-large-file-confirm-cancel-lock-check-original-bytes-clear-callback");
  await files(".set-upload input[type=file]", ["image-1.png", "image-2.png"]);
  await until(async () => await count() === 2, "multi-select");
  const dropPoint = await evaluate("(() => { const r = document.querySelector('.product-image-upload-surface').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()");
  for (const type of ["dragEnter", "dragOver", "drop"]) await cdp("Input.dispatchDragEvent", { type, ...dropPoint,
    data: { items: [], files: [resolve(fixture, "image-6.png")], dragOperationsMask: 1 } });
  await until(async () => await count() === 3, "drag and drop");
  await files(".set-upload input[type=file]", ["image-3.png", "image-4.png", "image-5.png"]);
  await until(async () => await count() === 6, "six images");
  assert(await evaluate("document.querySelector('.set-upload input[type=file]').disabled"));
  const positions = await evaluate("[...document.querySelectorAll('.set-upload-tile')].map(e => { const r = e.getBoundingClientRect(); return { x:r.x, y:r.y, width:r.width }; })");
  assert.equal(positions.length, 6);
  assert.equal(positions[0].y, positions[2].y);
  assert(positions[3].y > positions[0].y);
  assert(positions.every(position => position.width <= 90));
  assert.equal(await evaluate("document.querySelector('.product-image-upload-thumb-caption').textContent.trim()"), "主图");
  assert.equal(await evaluate("document.querySelectorAll('.set-replace').length"), 0);
  const firstTile = await evaluate("(() => { const r = document.querySelector('.set-upload-tile').getBoundingClientRect(); return { x:r.x+40, y:r.y+40 }; })()");
  await cdp("Input.dispatchMouseEvent", { type: "mouseMoved", ...firstTile });
  await screenshot("hover");
  await evaluate("document.querySelector('button[aria-label=\"预览图片 image-1.png\"]').click()");
  await until(() => evaluate("!!document.querySelector('.ant-image-preview img')"), "large image preview");
  assert(await evaluate("[...document.querySelectorAll('.ant-image-preview button')].filter(e => e.getClientRects().length).every(e => !['close', 'left', 'right', 'rotateLeft', 'rotateRight', 'zoomIn', 'zoomOut', 'flipX', 'flipY'].includes(e.getAttribute('aria-label')))"));
  await evaluate("document.querySelector('button[aria-label=\"下一张图片\"]').click()");
  await until(() => evaluate("document.querySelector('.ant-image-preview')?.innerText.includes('2 / 6')"), "localized next image");
  await evaluate("document.querySelector('button[aria-label=\"上一张图片\"]').click()");
  await until(() => evaluate("document.querySelector('.ant-image-preview')?.innerText.includes('1 / 6')"), "localized previous image");
  await screenshot("preview");
  await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  await until(() => evaluate("!document.querySelector('.ant-image-preview') || !document.querySelector('.ant-image-preview').getClientRects().length"), "close preview with Escape");
  await until(() => evaluate("document.activeElement?.getAttribute('aria-label') === '预览图片 image-1.png'"), "restore preview trigger focus");
  assert.equal(await count(), 6);
  cases.push("select-drop-six-limit-three-column-grid-main-label-hover-preview");
  await screenshot("light");
  await click("测试处理中");
  await until(() => evaluate("document.body.innerText.includes('正在上传并处理图片')"), "controlled processing overlay");
  assert(await evaluate("document.querySelector('.set-upload input[type=file]').disabled"));
  assert(await evaluate("document.querySelector('button[aria-label=\"移除图片 image-1.png\"]').disabled"));
  assert(await evaluate("[...document.querySelectorAll('button')].some(e => e.textContent.replace(/\\s/g, '') === '清空' && e.disabled)"));
  assert(await evaluate("![...document.querySelectorAll('.ant-modal button')].some(e => !e.disabled)"));
  await screenshot("processing");
  await click("测试失败");
  await until(() => evaluate("![...document.querySelectorAll('.ant-modal')].some(e => e.getClientRects().length && e.innerText.includes('正在上传并处理图片'))"), "failed receipt closes processing overlay");
  assert.equal(await count(), 6);
  await click("重试本次上传");
  assert.equal(await evaluate("document.querySelector('#fixture-action').textContent"), "retry");
  await screenshot("failed");
  await click("测试逐项失败");
  await evaluate("document.querySelector('button[aria-label=\"重试上传 失败图片.png\"]').click()");
  assert.equal(await evaluate("document.querySelector('#fixture-action').textContent"), "retry:0");
  await evaluate("document.querySelector('button[aria-label=\"继续上传 未开始图片.png\"]').click()");
  assert.equal(await evaluate("document.querySelector('#fixture-action').textContent"), "retry:1");
  await evaluate("document.querySelector('button[aria-label=\"放弃上传 失败图片.png\"]').click()");
  assert.equal(await evaluate("document.querySelector('#fixture-action').textContent"), "discard:0");
  assert.equal(await count(), 6);
  await screenshot("individual-failures");
  await click("测试未知");
  assert(await evaluate("document.querySelector('button[aria-label=\"移除图片 image-1.png\"]').disabled"));
  assert(!(await evaluate("[...document.querySelectorAll('button')].some(e => e.textContent.includes('重试本次上传'))")));
  await click("核验上传结果");
  assert.equal(await evaluate("document.querySelector('#fixture-action').textContent"), "resolve");
  await screenshot("unknown");
  await click("测试恢复");
  await click("测试分析锁定");
  assert(await evaluate("document.querySelector('button[aria-label=\"移除图片 image-1.png\"]').disabled"));
  assert(await evaluate("document.body.innerText.includes('AI 分析中，请先取消分析再修改图片')"));
  assert(!(await evaluate("document.querySelector('button[aria-label=\"预览图片 image-1.png\"]').disabled")));
  cases.push("processing-unknown-analysis-lock-retain-existing-images");
  await click("测试恢复");
  await evaluate("document.querySelector('button[aria-label=\"移除图片 image-1.png\"]').click()");
  await until(async () => await count() === 5, "remove one image");
  assert.equal(await evaluate("document.querySelectorAll('.ant-popconfirm').length"), 0);
  assert.equal(await evaluate("document.querySelector('.product-image-upload-thumb-caption').textContent.trim()"), "主图");
  assert(await evaluate("document.querySelector('.set-upload-tile button[aria-label=\"预览图片 image-2.png\"]') !== null"));
  await files(".set-upload input[type=file]", ["image-7.png"]);
  await until(async () => await count() === 6, "add after deleting primary");
  await click("测试清空中");
  await until(() => evaluate("document.querySelector('.set-upload input[type=file]').disabled"), "clear locks upload");
  assert(await evaluate("document.querySelector('button[aria-label=\"移除图片 image-2.png\"]').disabled"));
  await click("测试恢复");
  await click("清空");
  await until(async () => await count() === 0, "clear returns empty upload panel");
  assert.equal(await evaluate("document.querySelector('#fixture-action').textContent"), "clear");
  await files(".set-upload input[type=file]", ["image-1.png"]);
  await until(async () => await count() === 1, "image before external removal");
  await evaluate("document.querySelector('button[aria-label=\"预览图片 image-1.png\"]').click()");
  await until(() => evaluate("!!document.querySelector('.ant-image-preview img')"), "preview before external removal");
  await click("测试外部移除");
  await until(() => evaluate("document.activeElement?.textContent.trim() === '从本地上传'"), "focus returns to visible upload action when last preview image is removed");
  await evaluate("[...document.querySelectorAll('button')].find(e => e.textContent.trim() === '从作品库选择').focus()");
  await cdp("Page.bringToFront");
  await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", text: "\r", unmodifiedText: "\r", windowsVirtualKeyCode: 13 });
  await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
  await until(() => evaluate("!!document.querySelector('.ant-modal') && document.querySelector('.ant-modal').innerText.includes('展示示例')"), "keyboard source dialog");
  assert(await evaluate("[...document.querySelectorAll('.ant-modal button')].some(e => e.textContent.includes('导入图片') && e.disabled)"));
  await screenshot("source-gallery");
  await evaluate("document.querySelector('.ant-modal input').focus()");
  await cdp("Input.insertText", { text: "没有这个示例" });
  await until(() => evaluate("document.querySelector('.ant-modal').innerText.includes('没有匹配的示例')"), "source empty state");
  await screenshot("source-empty");
  await evaluate("document.querySelector('.ant-modal-close').click()");
  await until(() => evaluate("!document.querySelector('.ant-modal') || !document.querySelector('.ant-modal').getClientRects().length"), "source dialog close");
  await click("从商品库选择");
  await until(() => evaluate("!!document.querySelector('.ant-modal') && document.querySelector('.ant-modal').innerText.includes('基础款商品')"), "product source examples");
  await screenshot("source-products");
  await evaluate("document.querySelector('.ant-modal-close').click()");
  await until(() => evaluate("!document.querySelector('.ant-modal') || !document.querySelector('.ant-modal').getClientRects().length"), "source dialog close");
  cases.push("remove-main-reassignment-clear-lock-keyboard-library-dialog-search-empty-no-import");
  await files(".set-upload input[type=file]", ["image-1.png", "image-2.png", "image-3.png", "image-4.png"]);
  await until(async () => await count() === 4, "images before theme and resize checks");
  await click("测试深色");
  await until(() => evaluate("document.documentElement.classList.contains('dark')"), "dark mode");
  await screenshot("dark");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 760, height: 1000, deviceScaleFactor: 1, mobile: false });
  assert(await evaluate("document.documentElement.scrollWidth <= innerWidth"));
  await screenshot("desktop-narrow");
  cases.push("light-dark-desktop-resize");
  assert.deepEqual(errors, []);
  assert.deepEqual(apiRequests, []);
  writeFileSync(resolve(evidence, "results.json"), JSON.stringify({ scope: "isolated component, not server integration", cases, errors, apiRequests }, null, 2));
  console.log(JSON.stringify({ passed: cases, evidence }, null, 2));
} catch (error) {
  if (socket?.readyState === WebSocket.OPEN) {
    await screenshot("failure").catch(() => {});
    console.error(await evaluate("document.body.innerText").catch(() => "unavailable"));
    console.error(await evaluate("JSON.stringify({ active: document.activeElement?.outerHTML?.slice(0, 600), preview: document.querySelector('.ant-image-preview')?.className })").catch(() => "focus unavailable"));
  }
  console.error(serverLog.slice(-3000));
  throw error;
} finally {
  socket?.close();
  for (const child of [chrome, vite]) {
    if (!child || child.exitCode !== null) continue;
    if (process.platform === "win32") spawnSync("taskkill.exe", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
    else child.kill();
  }
}
