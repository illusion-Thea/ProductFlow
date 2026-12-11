import assert from "node:assert/strict";

export async function verifyResultReviews({ api, evaluate, click, wait, step, fill, screenshot,
  root, context, writes, reload, cdp }) {
  const panel = "document.querySelector('.set-workflow-panel')";
  const section = "document.querySelector('.set-result-review')";
  const item = context.snapshot.items[0].item_id;
  const versions = await api(`/api/image-sets/${root.id}/items/${item}/composites?context_id=${context.id}`);
  const v1 = versions.find(v => v.version_no === 1), v2 = versions.find(v => v.version_no === 2);
  const reports = version => api(`/api/image-sets/${root.id}/composites/${version.id}/reviews`);
  const reviewPosts = () => writes.filter(r => /\/composites\/[^/]+\/reviews$/.test(r.url)).length;
  async function view(version) {
    await evaluate("document.querySelector('[aria-label=查看成图版本]').focus()");
    for (const type of ["keyDown", "keyUp"]) await cdp("Input.dispatchKeyEvent", { type, key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
    await wait(() => evaluate(`(() => {const e=[...document.querySelectorAll('.ant-select-item-option')].find(e=>e.title==='成图 V${version.version_no}'&&e.getClientRects().length);if(!e)return false;e.click();return true;})()`), "select reviewed image by keyboard and option");
    await wait(() => evaluate(`${section}?.innerText.includes('检查成图 V${version.version_no}')`), "review tied to viewed image");
  }
  await step(3);
  const initialWrites = writes.length;
  await view(v2); await view(v1); await reload(); await step(3);
  await wait(() => evaluate(`${section}?.innerText.includes('此版本尚无检查报告')`), "empty exact-version review");
  assert.equal(writes.length, initialWrites, "opening, switching and refresh must not submit work");
  await evaluate(`(() => {const original=window.fetch;let dropped=false;window.fetch=async(...args)=>{const result=await original(...args);if(!dropped&&String(args[0]).endsWith('/reviews')&&args[1]?.method==='POST'){dropped=true;window.reviewReceiptLost=true;throw new TypeError('synthetic lost review receipt');}return result;};})()`);
  await click("AI 检查此版本", section);
  await wait(() => evaluate("window.reviewReceiptLost===true"), "review accepted before lost receipt");
  await wait(() => evaluate(`${section}?.innerText.includes('本槽提交结果尚未核验')`), "review-only pending receipt");
  await click("核验原提交", section);
  await wait(() => evaluate(`!${section}?.innerText.includes('本槽提交结果尚未核验')&&${section}?.innerText.includes('文件核验（程序读取）')`), "exact receipt and persisted report");
  assert.equal(reviewPosts(), 1);
  const first = (await reports(v1))[0];
  assert.equal(first.document.composite_id, v1.id); assert.equal(first.document.file_facts.sha256, v1.sha256);
  assert.equal(first.document.items.length, 6);
  await screenshot("s8-review-light-files-and-observations");
  await view(v2);
  await wait(() => evaluate(`${section}?.innerText.includes('此版本尚无检查报告')&&!${section}?.innerText.includes('文件核验（程序读取）')`), "V1 report never appears on V2");
  await click("AI 检查此版本", section);
  await wait(() => evaluate(`${section}?.innerText.includes('文件核验（程序读取）')`), "independent V2 review");
  assert.equal((await reports(v2))[0].document.composite_id, v2.id);
  await view(v1);
  await wait(() => evaluate(`${section}?.innerText.includes('文件核验（程序读取）')`), "V1 history restored");
  await click("重新检查此版本", section);
  await wait(async () => (await reports(v1)).length === 2, "explicit recheck appends report");
  assert.deepEqual((await reports(v1))[1], first);
  assert.equal(reviewPosts(), 3);
  // This explicit base action opens a new draft; subsequent issue selection only edits local text.
  await click("以查看版本为修改基准", panel);
  await wait(() => evaluate(`!document.querySelector('textarea[aria-label="本次修改要求"]')?.disabled`), "editable chosen base");
  await fill('textarea[aria-label="本次修改要求"]', "保留我手写的修改要求。");
  const beforeAppend = writes.length;
  await wait(() => evaluate(`(() => {const box=${section}?.querySelector('.ant-collapse input[type=checkbox]');if(!box||box.disabled)return false;box.click();return true;})()`), "select a concrete review observation");
  await click("将选中问题加入改稿要求", section);
  await wait(() => evaluate(`document.querySelector('textarea[aria-label="本次修改要求"]')?.value.includes('来自成图 V1 的检查报告')`), "append review evidence to retained draft");
  assert(await evaluate(`document.querySelector('textarea[aria-label="本次修改要求"]').value.startsWith('保留我手写的修改要求。')`));
  assert.equal(writes.length, beforeAppend, "adding selected issues must not save, rewrite or generate");
  await evaluate("localStorage.setItem('productflow.theme','dark')"); await reload(); await step(3);
  await wait(() => evaluate(`${section}?.innerText.includes('文件核验（程序读取）')`), "report survives reload in dark theme");
  await screenshot("s8-review-dark-history");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1200, height: 900, deviceScaleFactor: 1, mobile: false });
  await wait(() => evaluate("Boolean(document.querySelector('.set-workbench-body.is-compact'))"), "compact desktop review");
  await click("当前图片工作流"); await step(3);
  await wait(() => evaluate(`${section}?.innerText.includes('文件核验（程序读取）')`), "review in desktop drawer");
  await screenshot("s8-review-compact-desktop");
  assert.equal(await evaluate("document.querySelectorAll('.set-filmstrip-track button').length"), 10);
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1000, deviceScaleFactor: 1, mobile: false });
  await wait(() => evaluate("!document.querySelector('.set-workbench-body.is-compact')"), "return desktop layout");
  await step(1);
  return "s8-explicit-review-exact-version-immutable-history-lost-receipt-files-issue-append-zero-image-calls-themes-desktop";
}
