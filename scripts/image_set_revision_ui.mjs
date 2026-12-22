import assert from "node:assert/strict";
import { resolve } from "node:path";

export async function verifyReferenceRevision({ api, evaluate, click, wait, step, fill, screenshot,
  root, context, config, writes, reload, cdp, setFile, draftPath }) {
  const panel = "document.querySelector('.set-workflow-panel')", dialog = "document.querySelector('[role=dialog]')";
  const item = context.snapshot.items[0].item_id;
  const viewKey = `productflow.workflow.view:${root.id}:${context.id}:${item}`;
  const pointerKey = `productflow.workflow.revision:${context.environment}:${root.id}:${context.id}:${item}`;
  const history = () => api(`/api/image-sets/${root.id}/items/${item}/composites?context_id=${context.id}`);
  const draft = async () => api(`/api/image-sets/${root.id}/image-revisions/${await evaluate(`sessionStorage.getItem(${JSON.stringify(pointerKey)})`)}`);
  async function view(version, id) {
    await evaluate("document.querySelector('[aria-label=查看成图版本]').focus()");
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
    await wait(() => evaluate(`(() => {const e=[...document.querySelectorAll('.ant-select-item-option')].find(e=>e.title==='成图 V${version}'&&e.getClientRects().length);if(!e)return false;e.click();return true;})()`), "choose exact viewed version");
    await wait(() => evaluate(`sessionStorage.getItem(${JSON.stringify(viewKey)})===${JSON.stringify(id)}`), "persist exact viewed version");
    await wait(() => evaluate(`${panel}?.innerText.includes('正在查看 V${version}')`), "viewed version label");
  }
  async function loseReceipt(suffix, method = "POST") {
    await evaluate(`(() => {const original=window.fetch;window.fetch=async(...args)=>{
      const response=await original(...args);
      if(args[1]?.method===${JSON.stringify(method)} && String(args[0]).endsWith(${JSON.stringify(suffix)}) && response.ok) {
        window.fetch=original;throw new TypeError('synthetic lost receipt');
      }
      return response;
    };})()`);
  }
  async function recover() {
    await wait(() => evaluate(`${panel}?.innerText.includes('本槽提交结果尚未核验')`), "scoped receipt retained");
    assert.equal(await evaluate(`[...document.querySelectorAll('button')].filter(e=>e.getClientRects().length && /核验原提交|核验上次提交/.test(e.innerText)).length`), 1);
    await click("核验原提交", panel);
    await wait(() => evaluate(`!${panel}?.innerText.includes('本槽提交结果尚未核验')`), "scoped receipt resolved");
  }
  const uploads = () => writes.filter(row => row.url.endsWith("/reference-assets")).length;
  const before = uploads(), original = await api(draftPath(0));
  await step(0); await loseReceipt("/reference-assets");
  await setFile([resolve(config.root, "target.png")]);
  await wait(() => evaluate(`${panel}?.innerText.includes('本槽提交结果尚未核验')`), "target upload receipt lost");
  await click("下一张", panel);
  await wait(() => evaluate("document.querySelector('.set-config')?.innerText.includes('核验上次提交')"), "global fallback on another slot");
  await click("上一张", panel); await step(3);
  await recover();
  await wait(() => evaluate(`${panel}?.innerText.includes('使用已上传目标图')`), "recovered upload available in review step");
  assert.equal((await api(draftPath(0))).reference_asset_id, original.reference_asset_id);
  assert.equal(uploads(), before + 1);
  const v1 = (await history())[0];
  await loseReceipt("/image-revisions");
  await click("以查看版本为修改基准", panel);
  await recover();
  await wait(() => evaluate(`${panel}?.innerText.includes('修改基准：V1')`), "chosen source");
  await fill('textarea[aria-label="本次修改要求"]', "背景改为浅蓝色，只改背景，保留商品与文字。");
  const id = (await draft()).id;
  const backup = () => evaluate(`JSON.parse(sessionStorage.getItem(${JSON.stringify(pointerKey + ":" + id)}))`);
  const saves = () => writes.filter(row => row.method === "PATCH" && row.url.endsWith("/image-revisions/" + id)).length;
  const beforeSave = saves();
  await loseReceipt("/image-revisions/" + id, "PATCH");
  await click("保存改稿草稿", panel);
  await recover();
  const committed = await draft();
  assert(committed.natural_language_feedback.includes("浅蓝色"));
  await wait(async () => (await backup())?.dirty === false, "committed revision save reconciled");
  assert.equal((await backup()).baseVersion, committed.row_version);
  assert.equal(saves(), beforeSave + 1);
  assert(!await evaluate(`${panel}.innerText.includes('服务器草稿已更新')`));
  // A later local edit while a save receipt is missing must survive the page-level resolver.
  await fill('textarea[aria-label="本次修改要求"]', "背景改为浅蓝色，保留原文字。");
  await loseReceipt("/image-revisions/" + id, "PATCH");
  await click("保存改稿草稿", panel);
  await wait(() => evaluate(`${panel}?.innerText.includes('本槽提交结果尚未核验')`), "second PATCH lost");
  await wait(async () => (await draft()).row_version > committed.row_version, "second PATCH committed");
  const changed = { ...await backup(), natural_language_feedback: "回执之后的新输入" };
  await evaluate(`sessionStorage.setItem(${JSON.stringify(pointerKey + ":" + id)}, ${JSON.stringify(JSON.stringify(changed))})`);
  await reload(); await step(0);
  await click("核验上次提交", "document.querySelector('.set-config')");
  await wait(() => evaluate("!document.querySelector('.set-config').innerText.includes('核验上次提交')"), "fallback resolved PATCH");
  await step(3);
  await wait(() => evaluate(`${panel}?.innerText.includes('服务器草稿已更新')`), "real conflict preserved");
  assert.deepEqual(await backup(), changed);
  assert.equal(await evaluate(`document.querySelector('textarea[aria-label="本次修改要求"]').value`), changed.natural_language_feedback);
  assert.equal(saves(), beforeSave + 2);
  await click("使用服务器版本", panel);
  const initial = await draft();
  await click("下一张", panel); await click("上一张", panel); await step(3);
  await reload(); await step(3);
  await wait(() => evaluate(`document.querySelector('textarea[aria-label="本次修改要求"]')?.value.includes('浅蓝色')`), "revision survives slot switch and reload");
  assert.equal((await draft()).source_composite.id, v1.id);
  await click("整理修改提示词", panel);
  await wait(() => evaluate(`${panel}?.innerText.includes('修改项')&&${panel}?.innerText.includes('保留项')`), "rewrite candidate fields");
  assert.equal((await draft()).row_version, initial.row_version, "text completion cannot replace draft");
  await click("选用此方案", panel);
  await wait(async () => (await draft()).selected_prompt_version_id, "explicit revision candidate selection");
  await click("预检并生成修改版", panel);
  await wait(() => evaluate(`${dialog}?.innerText.includes('2 张输入图片')`), "base plus mandatory original");
  await screenshot("s7-revision-preflight");
  await click("取消", dialog);
  assert.equal((await history()).length, 1);
  await wait(() => evaluate("!document.querySelector('[role=dialog]')"), "closed preflight");
  await evaluate(String.raw`(() => {const original=window.fetch;let dropped=false;window.fetch=async(...args)=>{const result=await original(...args);if(!dropped&&/\/image-revisions\/[^/]+\/confirm$/.test(String(args[0]))){dropped=true;window.revisionReceiptLost=true;throw new TypeError('synthetic revision receipt loss');}return result;};})()`);
  const posts = writes.filter(r=>/\/image-revisions\/[^/]+\/confirm$/.test(r.url)).length;
  await click("预检并生成修改版", panel); await click("预检并生成修改版", dialog);
  await wait(() => evaluate("window.revisionReceiptLost===true"), "revision response lost after server response");
  await wait(() => evaluate(`${panel}?.innerText.includes('本槽提交结果尚未核验')`), "lost revision receipt");
  await click("核验原提交", panel);
  await wait(() => evaluate(`!${panel}?.innerText.includes('本槽提交结果尚未核验')`), "recovered revision receipt");
  assert.equal(writes.filter(r=>/\/image-revisions\/[^/]+\/confirm$/.test(r.url)).length, posts+1);
  const v2 = await wait(async () => (await history()).find(v=>v.version_no===2), "second revision version");
  assert.equal(v2.parent_composite_id, v1.id);
  await step(3);
  await wait(() => evaluate(`${panel}?.innerText.includes('正在查看 V2')`), "view new version");
  await click("采用", panel); await click("设为当前成品", panel);
  const round = () => api(`/api/image-sets/${root.id}/generations/${v2.generation_id}`);
  await wait(async () => (await round()).items.find(p=>p.item_id===item).current_composite?.id===v2.id, "explicit current selection");
  await view(1, v1.id);
  assert.equal((await round()).items.find(p=>p.item_id===item).current_composite.id, v2.id);
  await click("以查看版本为修改基准", panel);
  await fill('textarea[aria-label="本次修改要求"]', "仅调整光线，保留当前基准的商品、背景和文字。");
  await fill('textarea[aria-label="修改提示词"]', "仅增强画面亮度，其他细节保持不变。");
  await click("保存改稿草稿", panel);
  await wait(async () => (await draft()).prompt.includes("增强"), "saved second revision");
  await view(2, v2.id);
  await wait(() => evaluate(`${panel}?.innerText.includes('修改基准：V1')`), "view never changes fixed base");
  await view(1, v1.id);
  await click("预检并生成修改版", panel); await click("预检并生成修改版", dialog);
  const v3 = await wait(async () => (await history()).find(v=>v.version_no===3), "third revision version");
  assert.equal(v3.parent_composite_id, v1.id);
  assert.equal((await round()).items.find(p=>p.item_id===item).current_composite.id, v2.id);
  await reload(); await step(3);
  await wait(() => evaluate(`${panel}?.innerText.includes('正在查看 V1')&&${panel}?.innerText.includes('修改基准：V1')`), "view and base survive new output and reload");
  await screenshot("s7-v1-view-v1-base-v2-current-v3-history");
  for (const version of [v1,v2,v3]) assert.equal((await evaluate(`(async()=>{const r=await fetch(${JSON.stringify(version.download_url)});return r.status})()`)),200);
  await step(1);
  return "s7-explicit-base-rewrite-selection-preflight-parent-current-lost-receipt-history-refresh";
}
