import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";
import { beginImageSetIntent, isImageSetIntentResponse, readImageSetIntent } from "./imageSetIntent";
import { isWorkflowOperationReceipt, isWorkflowStatus, workflowExecutionWriteResponse } from "./imageSetWorkflowExecutionContracts";
import type { WorkflowOperationReceipt, WorkflowStatus } from "./imageSetWorkflowExecutionTypes";

const root = "11111111-1111-4111-8111-111111111111";
const context = "22222222-2222-4222-8222-222222222222";
const item = "33333333-3333-4333-8333-333333333333";
const draft = "44444444-4444-4444-8444-444444444444";
const op = "55555555-5555-4555-8555-555555555555";
const other = "66666666-6666-4666-8666-666666666666";
const environment = "e".repeat(64);
const receipt: WorkflowOperationReceipt = { environment, set_id: root, context_id: context, item_id: item,
  operation_id: op, accepted_draft_version: 3, accepted_revision_version: null, operation: {
    id: op, task: "reference_analysis", kind: "text", state: "queued", row_version: 1, phase: "queued",
    slot_draft_id: draft, revision_draft_id: null, composite_id: null, generation_id: null, parent_operation_id: null,
    wait_closed: false, cancel_requested: false, allowed_actions: ["cancel"], error: null, request_id: null,
    request_outcome: null, cost_state: null, is_mock: null,
  } };
const route = `image_sets:${root}:workflow:${context}:${item}:analyses`;
const payload = { expected_draft_id: draft, expected_draft_version: 3 };
const json = (value: unknown) => new Response(JSON.stringify(value), { headers: { "Content-Type": "application/json" } });
beforeEach(() => {
  vi.unstubAllGlobals();
  const values = new Map<string, string>();
  vi.stubGlobal("sessionStorage", { getItem: (k: string) => values.get(k) ?? null,
    setItem: (k: string, v: string) => { values.set(k, v); }, removeItem: (k: string) => values.delete(k) });
});

describe("scoped workflow execution receipts", () => {
  it("requires the exact environment, slot, draft and accepted version", async () => {
    const intent = await beginImageSetIntent(sessionStorage, environment, route, payload);
    expect(isImageSetIntentResponse(receipt, intent)).toBe(true);
    for (const changed of [{ environment: "a".repeat(64) }, { set_id: other }, { item_id: other },
      { context_id: other }, { accepted_draft_version: 2 }, { operation_id: other },
      { operation: { ...receipt.operation, slot_draft_id: other } },
      { operation: { ...receipt.operation, generation_id: other } }]) {
      expect(isImageSetIntentResponse({ ...receipt, ...changed }, intent)).toBe(false);
    }
    expect(readImageSetIntent(sessionStorage)).toEqual(intent);
  });
  it("matches rewrite/review source and explicit retry parent", () => {
    const rewrite = { ...receipt, accepted_revision_version: 2,
      operation: { ...receipt.operation, task: "prompt_rewrite", revision_draft_id: other } };
    expect(workflowExecutionWriteResponse(rewrite, `image_sets:${root}:image-revisions:${other}:prompt-rewrites`, environment)).toBe(true);
    expect(workflowExecutionWriteResponse(rewrite, `image_sets:${root}:image-revisions:${draft}:prompt-rewrites`, environment)).toBe(false);
    const review = { ...receipt, accepted_draft_version: null,
      operation: { ...receipt.operation, task: "result_review", slot_draft_id: null, composite_id: other } };
    expect(workflowExecutionWriteResponse(review, `image_sets:${root}:composites:${other}:reviews`, environment)).toBe(true);
    expect(isWorkflowOperationReceipt({ ...review, accepted_draft_version: 3 }, root)).toBe(false);
    const retryRoute = `image_sets:${root}:workflow-operations:${other}:retry`;
    expect(workflowExecutionWriteResponse(receipt, retryRoute, environment)).toBe(false);
    expect(workflowExecutionWriteResponse({ ...receipt, operation: { ...receipt.operation, parent_operation_id: other } }, retryRoute, environment)).toBe(true);
    expect(workflowExecutionWriteResponse(receipt, `image_sets:${root}:workflow-operations:${other}:cancel`, environment)).toBe(false);
  });
  it("retains a lost response and resolves it without submitting again", async () => {
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment })).mockRejectedValueOnce(new TypeError("lost response"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.submitImageSetReferenceAnalysis(root, context, item, payload)).rejects.toThrow("lost response");
    const pending = readImageSetIntent(sessionStorage)!;
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 202, response: { ...receipt, accepted_draft_version: 2 } }));
    await expect(api.resolveImageSetWrite()).rejects.toThrow("尚未核验");
    expect(readImageSetIntent(sessionStorage)?.key).toBe(pending.key);
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 202, response: receipt }));
    expect((await api.resolveImageSetWrite()).status).toBe("committed");
    expect(readImageSetIntent(sessionStorage)).toBeNull();
    const submissions = fetch.mock.calls.filter(([url]) => String(url).endsWith("/analyses"));
    expect(submissions).toHaveLength(1);
    expect(submissions[0][1].credentials).toBe("include");
    expect(submissions[0][1].headers["X-Image-Set-Environment"]).toBe(environment);
  });
  it("binds a review retry receipt to its exact composite even within the same slot", async () => {
    const retryRoute = `image_sets:${root}:workflow-operations:${other}:retry`;
    const intent = await beginImageSetIntent(sessionStorage, environment, retryRoute, {},
      { rootId: root, contextId: context, itemId: item, resourceId: draft, group: "review" });
    const review = { ...receipt, accepted_draft_version: null,
      operation: { ...receipt.operation, task: "result_review", slot_draft_id: null,
        composite_id: draft, parent_operation_id: other } };
    expect(isImageSetIntentResponse(review, intent)).toBe(true);
    expect(isImageSetIntentResponse({ ...review, operation: { ...review.operation, composite_id: other } }, intent)).toBe(false);
    expect(readImageSetIntent(sessionStorage)).toEqual(intent);
  });
  it("rejects unbounded, duplicate and cross-context status without issuing writes", async () => {
    const slot = { item_id: item, draft_id: draft, draft_row_version: 3, artifact_revision: 0,
      preparation_admission: { can_submit: false, requires_acknowledgement: false },
      latest_prompt_version_id: null, latest_review_id: null, preparation: receipt.operation, image: null, review: null };
    const status: WorkflowStatus = { environment, set_id: root, context_id: context, source_current: true,
      status_revision: "a".repeat(64), items: [slot] };
    expect(isWorkflowStatus(status, root, context)).toBe(true);
    expect(isWorkflowStatus({ ...status, items: [{ ...slot, preparation_admission: undefined }] }, root, context)).toBe(false);
    expect(isWorkflowStatus({ ...status, items: [{ ...slot, preparation_admission: { can_submit: "true", requires_acknowledgement: false } }] }, root, context)).toBe(false);
    expect(isWorkflowStatus({ ...status, items: [slot, slot] }, root, context)).toBe(false);
    expect(isWorkflowStatus({ ...status, items: Array(11).fill(slot) }, root, context)).toBe(false);
    const fetch = vi.fn().mockResolvedValueOnce(json({ ...status, context_id: other })).mockResolvedValueOnce(json(status));
    vi.stubGlobal("fetch", fetch);
    await expect(api.getImageSetWorkflowStatus(root, context)).rejects.toThrow("响应不匹配");
    expect(await api.getImageSetWorkflowStatus(root, context)).toEqual(status);
    expect(readImageSetIntent(sessionStorage)).toBeNull();
  });
});
