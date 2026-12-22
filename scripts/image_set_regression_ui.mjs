import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { randomUUID } from "node:crypto";

export async function verifyTenSlotRegression({ api, evaluate, click, wait, step, fill, screenshot,
  config, reload, navigate, readyPanel, web, cdp, port, environment }) {
  let root = await api("/api/image-sets", { title: "S9 十槽独立素材与双标签回归" });
  const form = new FormData();
  form.append("expected_row_version", root.row_version);
  form.append("images", new Blob([readFileSync(resolve(config.root, "product.png"))], { type: "image/png" }), "product.png");
  root = await api(`/api/image-sets/${root.id}/assets`, form);
  const context = await api(`/api/image-sets/${root.id}/workflow-contexts`, { expected_row_version: root.row_version });
  const path = i => `/api/image-sets/${root.id}/workflow-contexts/${context.id}/items/${context.snapshot.items[i].item_id}/draft`;
  await evaluate(`sessionStorage.setItem('productflow.workflow.context:${root.id}',${JSON.stringify(context.id)})`);
  await navigate(`${web}/product-images?set=${root.id}`); await readyPanel();
  const panel = "document.querySelector('.set-workflow-panel')", drafts = [];
  async function slot(i) {
    await evaluate(`document.querySelectorAll('.set-filmstrip-track button')[${i}].click()`);
    await wait(() => evaluate(`document.querySelectorAll('.set-filmstrip-track button')[${i}]?.getAttribute('aria-pressed')==='true'`), "selected slot");
    await step(0);
  }
  for (let i = 0; i < 10; i++) {
    await slot(i);
    const doc = await cdp("DOM.getDocument");
    const input = await cdp("DOM.querySelector", { nodeId: doc.root.nodeId, selector: ".set-workflow-panel input[type=file]" });
    await cdp("DOM.setFileInputFiles", { nodeId: input.nodeId, files: [resolve(config.root, `slot-${i + 1}.png`)] });
    await wait(async () => (await api(path(i))).reference_asset_id, `slot ${i + 1} upload`);
    await wait(() => evaluate(`${panel}?.innerText.includes('本图草稿已保存')`), "upload saved");
    await step(1); await fill("#workflow-copy", `第 ${i + 1} 槽独立文案`);
    await fill("#workflow-prompt", `第 ${i + 1} 槽独立构图，保持商品原貌`);
    await click("保存本图草稿", panel);
    drafts.push(await wait(async () => { const row = await api(path(i));
      return row.copy === `第 ${i + 1} 槽独立文案` && row.visual_prompt.startsWith(`第 ${i + 1} 槽`) && row; }, "saved independent draft"));
  }
  assert.equal(new Set(drafts.map(row => row.reference_asset_id)).size, 10);
  const references = await Promise.all(drafts.map(row => api(`/api/image-sets/${root.id}/reference-assets/${row.reference_asset_id}`)));
  assert.equal(new Set(references.map(row => row.sha256)).size, 10);
  await reload();
  for (let i = 0; i < 10; i++) {
    await slot(i);
    await wait(() => evaluate(`Boolean(${panel}?.querySelector('img[alt="slot-${i + 1}.png"]')?.naturalWidth)`), "correct target preview after refresh");
    assert((await evaluate(`${panel}.querySelector('img[alt="slot-${i + 1}.png"]').src`)).endsWith(references[i].content_url));
    await step(1);
    await wait(() => evaluate(`document.querySelector('#workflow-copy')?.value===${JSON.stringify(drafts[i].copy)}`), "correct copy");
    assert.equal(await evaluate("document.querySelector('#workflow-prompt').value"), drafts[i].visual_prompt);
    assert.deepEqual(await api(path(i)), drafts[i]);
  }
  await screenshot("s9-ten-distinct-targets-refreshed");
  // Two real browser tabs repeat the same frozen intent. Different-key races are covered on PostgreSQL separately.
  await slot(0);
  const target = await cdp("Target.createTarget", { url: `${web}/product-images?set=${root.id}` });
  const info = await wait(async () => (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(r => r.id === target.targetId), "second tab");
  const socket = new WebSocket(info.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
  let sequence = 0; const pending = new Map();
  socket.onmessage = ({ data }) => { const message = JSON.parse(data); if (!message.id) return;
    const action = pending.get(message.id); pending.delete(message.id);
    if (message.error) action.fail(new Error(JSON.stringify(message.error))); else action.ok(message.result); };
  async function run(expression) {
    const result = await new Promise((ok, fail) => { const id = ++sequence; pending.set(id, { ok, fail });
      socket.send(JSON.stringify({ id, method: "Runtime.evaluate", params: { expression, returnByValue: true, awaitPromise: true } })); });
    assert(!result.exceptionDetails, JSON.stringify(result.exceptionDetails)); return result.result.value;
  }
  let receipts;
  try {
    await wait(() => run("location.pathname==='/product-images'&&document.readyState==='complete'"), "second tab ready");
    const expression = `(async()=>{const r=await fetch(${JSON.stringify(path(0).replace(/draft$/, "analyses"))},
      {method:'POST',credentials:'include',headers:${JSON.stringify({ "Content-Type": "application/json",
        "X-Image-Set-Environment": environment, "Idempotency-Key": randomUUID() })},
        body:${JSON.stringify(JSON.stringify({ expected_draft_id: drafts[0].id, expected_draft_version: drafts[0].row_version }))}});
      return {status:r.status,body:await r.json()};})()`;
    receipts = await Promise.all([evaluate(expression), run(expression)]);
    assert.deepEqual(receipts.map(r => r.status), [202, 202]); assert.deepEqual(receipts[0], receipts[1]);
    await wait(async () => (await api(`/api/image-sets/${root.id}/workflow-operations/${receipts[0].body.operation_id}`)).operation.state === "succeeded", "one shared analysis");
    const versions = await api(path(0).replace(/draft$/, "prompt-versions"));
    assert.equal(versions.filter(v => v.source === "reference_analysis").length, 1);
    assert.deepEqual(await api(path(0)), drafts[0]);
  } finally { socket.close(); await cdp("Target.closeTarget", { targetId: target.targetId }); }
  writeFileSync(resolve(config.root, "s9-ten-slots.json"), JSON.stringify({ root: root.id, context: context.id,
    drafts, references, receipts, expectedModelCalls: 1 }, null, 2));
  return ["s9-ten-distinct-targets-copy-prompts-refresh-no-cross-slot-data", "s9-two-browser-tabs-one-intent-one-analysis-receipt"];
}
