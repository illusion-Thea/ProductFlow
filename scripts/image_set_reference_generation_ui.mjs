import assert from "node:assert/strict";
import { resolve } from "node:path";

// This runs only under the registered mock browser runner. It never configures a real provider.
export async function verifyReferenceGeneration({ api, evaluate, click, wait, step, fill, screenshot,
  root, context, draftPath, setFile, config, writes, reload }) {
  const panel = "document.querySelector('.set-workflow-panel')";
  const dialog = "document.querySelector('[role=dialog]')";
  const roundPath = `/api/image-sets/${root.id}/workflow-contexts/${context.id}/generation`;
  async function confirmPlan(index, prompt) {
    await step(1); await fill("#workflow-copy", ""); await fill("#workflow-prompt", prompt);
    await click("保存本图草稿", panel);
    await wait(async () => (await api(draftPath(index))).visual_prompt === prompt, "saved generation plan");
    await click("确认方案", panel); await click("确认方案", dialog);
    await wait(async () => (await api(draftPath(index))).confirmed_prompt_version_id, "confirmed image plan");
    await step(2);
  }
  async function generatePreview() {
    await click("生成当前图", panel);
    await wait(() => evaluate("document.querySelector('[role=dialog]')?.innerText.includes('实际发送的完整提示词')"), "compiled preview");
    assert(await evaluate("document.querySelector('[role=dialog]').innerText.includes('1 张商品图片')"));
  }
  async function position(index) {
    const pointer = await api(roundPath);
    if (!pointer) return null;
    const round = await api(`/api/image-sets/${root.id}/generations/${pointer.id}`);
    return round.items.find(row => row.item_id === context.snapshot.items[index].item_id);
  }
  await confirmPlan(0, "商品原图完整居中，柔和侧光，无宣传文字。");
  await generatePreview(); await screenshot("s6-generation-preflight");
  await click("取消", dialog);
  await wait(() => evaluate("!document.querySelector('[role=dialog]')"), "cancelled preview closed");
  assert.equal(await api(roundPath), null, "Cancelling a preflight cannot accept a round or call a model");
  await generatePreview(); await click("生成当前图", dialog);
  const first = await wait(() => position(0).then(row => row?.operation && row), "first slot accepted");
  const round = await api(roundPath);
  assert.equal(round.workflow_mode, "reference_guided"); assert.equal(round.plan_version_id, null);
  assert.equal(round.items.length, 10); assert.equal(round.items.filter(row => row.operation).length, 1);
  // Move away immediately; finishing slot 1 cannot move the user away from slot 2.
  await click("下一张", panel); await step(0);
  await setFile([resolve(config.root, "target.png")]);
  await wait(async () => (await api(draftPath(1))).reference_asset_id, "other slot remains writable");
  await wait(() => evaluate(`${panel}?.innerText.includes('本图草稿已保存')`), "other slot upload receipt");
  await confirmPlan(1, "同一商品完整展示，简洁浅色背景，无宣传文字。");
  // The server commits once, but this tab loses its response. It must resolve that exact key.
  await evaluate(`(() => {const original=window.fetch;let dropped=false;window.fetch=async(...args)=>{const result=await original(...args);if(!dropped&&String(args[0]).endsWith('/generation/confirm')){dropped=true;throw new TypeError('synthetic image receipt loss');}return result;};})()`);
  const posts = writes.filter(row => row.url.endsWith("/generation/confirm")).length;
  await generatePreview(); await click("生成当前图", dialog);
  await wait(() => evaluate(`${panel}?.innerText.includes('本槽提交结果尚未核验')`), "unknown image receipt retained");
  await click("下一张", panel); await step(0);
  assert(await evaluate(`${panel}.querySelector('input[type=file]')&&!${panel}.querySelector('input[type=file]').disabled`));
  await click("上一张", panel); await click("核验原提交", panel);
  await wait(() => evaluate(`!${panel}?.innerText.includes('本槽提交结果尚未核验')`), "original image receipt recovered");
  assert.equal(writes.filter(row => row.url.endsWith("/generation/confirm")).length, posts + 1);
  const second = await wait(() => position(1).then(row => row?.composite && row), "second native composite");
  assert.equal((await api(roundPath)).id, round.id); assert.equal(second.composite.render_mode, "native");
  assert.equal(second.current_composite, null); assert.equal(second.composite.feedback, "undecided");
  await wait(() => evaluate("Boolean(document.querySelector('.set-image-stage a[href*=\"/download\"]'))"), "independent result download");
  const download = await evaluate(`(async () => {const r=await fetch(${JSON.stringify(second.composite.download_url)});const b=await r.arrayBuffer();return {status:r.status,size:b.byteLength,sha:Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',b))).map(v=>v.toString(16).padStart(2,'0')).join('')};})()`);
  assert.equal(download.status, 200); assert(download.size > 0);
  assert.equal(download.sha, second.composite.sha256);
  await reload(); await step(2);
  await wait(() => evaluate("Boolean(document.querySelector('.set-image-stage a[href*=\"/download\"]'))"), "result survives refresh");
  await screenshot("s6-second-slot-result");
  assert.equal((await api(roundPath)).items.filter(row => row.operation).length, 2);
  assert.equal((await position(0)).operation.id, first.operation.id);
  await click("上一张", panel); await step(1);
  return "s6-preflight-cancel-single-slot-shared-round-lost-receipt-download-reload-no-auto-selection";
}
