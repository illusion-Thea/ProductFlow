import assert from "node:assert/strict";

// Uses the existing runner's authenticated, mock-only PG/Redis environment and owned Chrome.
export async function verifyImageRecovery({ api, evaluate, click, wait, step, fill, screenshot,
  config, writes, reload, navigate, readyPanel, web, cdp, port }) {
  const panel = "document.querySelector('.set-workflow-panel')";
  const dialog = "document.querySelector('[role=dialog]')";
  const passed = [];
  async function openFixture(fixture) {
    await evaluate(`sessionStorage.setItem('productflow.workflow.context:${fixture.root}',${JSON.stringify(fixture.context)})`);
    await navigate(`${web}/product-images?set=${fixture.root}`); await readyPanel();
  }
  async function secondTab(fixture) {
    const target = await cdp("Target.createTarget", { url: `${web}/product-images?set=${fixture.root}` });
    const info = (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()).find(row => row.id === target.targetId);
    const socket = new WebSocket(info.webSocketDebuggerUrl);
    await new Promise((ok, fail) => { socket.onopen = ok; socket.onerror = fail; });
    let sequence = 0, loads = 0; const pending = new Map();
    socket.onmessage = ({ data }) => { const message = JSON.parse(data);
      if (message.method === "Page.loadEventFired") loads++;
      if (!message.id) return;
      const task = pending.get(message.id); pending.delete(message.id);
      if (message.error) task.fail(new Error(JSON.stringify(message.error))); else task.ok(message.result); };
    function command(method, params) { return new Promise((ok, fail) => {
      const id = ++sequence; pending.set(id, { ok, fail }); socket.send(JSON.stringify({ id, method, params })); }); }
    async function run(expression) {
      const result = await command("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
      if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
      return result.result.value;
    }
    try {
      await command("Page.enable", {});
      await wait(() => run("Boolean(document.querySelector('.set-workbench'))||document.body.innerText.includes('单图目标工作流')"), "second tab loaded");
      await run(`sessionStorage.setItem('productflow.workflow.context:${fixture.root}',${JSON.stringify(fixture.context)})`);
      await wait(() => run(`(() => {if(${panel})return true;const e=[...document.querySelectorAll('button')].find(e=>e.textContent==='单图目标工作流');
        if(!e)return false;e.click();return false;})()`), "second tab workflow selected");
      const before = loads; await command("Page.reload", {});
      await wait(() => loads > before, "second tab reload complete");
      await wait(() => run(`(() => {const e=document.querySelectorAll('.set-workflow-panel .ant-steps-item')[2];
        if(!e||e.classList.contains('ant-steps-item-disabled'))return false;e.querySelector('.ant-steps-item-title').click();
        return ${panel}?.innerText.includes('取消操作');})()`), "second tab generation management");
    } catch (error) { socket.close(); await cdp("Target.closeTarget", { targetId: target.targetId }); throw error; }
    return { run, close: async () => { socket.close(); await cdp("Target.closeTarget", { targetId: target.targetId }); } };
  }
  for (const [index, fixture] of config.fixtures.image_recovery.entries()) {
    await openFixture(fixture);
    if (!config.disabled && index === 0) {
      await step(1); await fill("#workflow-copy", "浏览器修改已受理图的当前草稿");
      await click("保存本图草稿", panel);
      await wait(async () => (await api(fixture.draft_paths[0])).copy === "浏览器修改已受理图的当前草稿", "saved edited image draft");
      await step(0); await click("移除目标图", panel); await click("保存本图草稿", panel);
      await wait(async () => (await api(fixture.draft_paths[0])).reference_asset_id === null, "saved removed reference");
    }
    await reload(); await step(2);
    assert(await evaluate(`${panel}.querySelector('.set-slot-controls .ant-btn-primary').disabled`));
    const drafts = await Promise.all(fixture.draft_paths.map(path => api(path)));
    const histories = await Promise.all(fixture.draft_paths.map(path => api(path.replace(/draft$/, "prompt-versions"))));
    const roundPath = `/api/image-sets/${fixture.root}/generations/${fixture.generation}`;
    const second = await secondTab(fixture);
    try {
      await second.run(`(() => {const button=[...${panel}.querySelectorAll('button')].find(e=>e.textContent.replaceAll(' ','')==='取消操作');
        if(!button||button.disabled)throw new Error('cancel unavailable');button.click();})()`);
      await wait(async () => (await api(roundPath)).items[0].operation.state === "cancelled", "second tab cancels original queued operation");
      await reload(); await step(2);
      assert(await evaluate(`${panel}.innerText.includes('已取消')`));
    } finally { await second.close(); }
    await click("下一张", panel); await step(2); await click("关闭未知等待", panel);
    await wait(async () => (await api(roundPath)).items[1].operation.wait_closed, "unknown wait closed after draft removal");
    if (config.disabled || index === 1) {
      await wait(() => evaluate(`(() => {const e=[...${panel}.querySelectorAll('button')].find(e=>e.textContent.replaceAll(' ','')==='显式重试');return e?.disabled;})()`), "paid retry stays disabled");
    }
    await click("下一张", panel); await step(2); await click("恢复本地保存", panel);
    await wait(async () => (await api(roundPath)).items[2].operation.state === "succeeded", "zero-model recovery through real Redis");
    const after = await api(roundPath);
    assert.deepEqual(after.items.slice(0, 3).map(row => row.operation.id), fixture.operations);
    assert(after.items.every(row => row.current_composite === null));
    assert.deepEqual(await Promise.all(fixture.draft_paths.map(path => api(path))), drafts);
    assert.deepEqual(await Promise.all(fixture.draft_paths.map(path => api(path.replace(/draft$/, "prompt-versions")))) , histories);
    await screenshot(`s6-p2-recovery-${config.disabled ? "disabled" : "enabled"}-${index}`);
    passed.push(`s6-image-management-${config.disabled ? "disabled" : "enabled"}-${index ? "readonly" : "current"}-two-tabs-cancel-close-local`);
  }
  if (!config.disabled) {
    const fixture = config.fixtures.image_risk;
    await openFixture(fixture); await step(2);
    const pointer = `/api/image-sets/${fixture.root}/workflow-contexts/${fixture.context}/generation`;
    const oldPath = `/api/image-sets/${fixture.root}/generations/${fixture.old_generation}`;
    const old = await api(oldPath), draft = await api(fixture.draft_path);
    assert.equal(await api(pointer), null);
    const posts = writes.filter(row => row.url.endsWith("/generation/confirm")).length;
    await click("生成当前图", panel);
    await wait(() => evaluate(`${dialog}?.innerText.includes('重复计费')`), "new context first-image risk warning");
    await screenshot("s6-p2-new-context-risk");
    await click("取消", dialog);
    await wait(() => evaluate(`!${dialog}`), "cancelled risk confirmation");
    assert.equal(await api(pointer), null);
    await evaluate(`(() => {const original=window.fetch;let dropped=false;window.fetch=async(...args)=>{
      const result=await original(...args);if(!dropped&&String(args[0]).endsWith('/generation/confirm')){
        dropped=true;throw new TypeError('synthetic P2 receipt loss');}return result;};})()`);
    await click("生成当前图", panel); await click("生成当前图", dialog);
    await wait(() => evaluate(`${panel}?.innerText.includes('本槽提交结果尚未核验')`), "risk acknowledgement receipt lost");
    await reload(); await click("核验原提交", panel);
    await wait(() => evaluate(`!${panel}?.innerText.includes('本槽提交结果尚未核验')`), "risk receipt resolved without resubmission");
    await wait(async () => (await api(pointer))?.items[0].operation?.state === "succeeded", "one new image via real queue");
    assert.equal(writes.filter(row => row.url.endsWith("/generation/confirm")).length, posts + 1);
    assert.deepEqual(await api(oldPath), old); assert.deepEqual(await api(fixture.draft_path), draft);
    passed.push("s6-new-context-risk-cancel-confirm-lost-receipt-refresh-single-request");
  }
  return passed;
}
