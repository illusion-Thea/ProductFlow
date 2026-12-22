import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";
import { executionPayloadHash } from "./executionIntent";
import { beginImageSetIntent, imageSetIntentKey, isImageSetIntentResponse, readImageSetIntent } from "./imageSetIntent";
import { isWorkflowCapabilities, isWorkflowContext, isWorkflowDraft, isWorkflowReference, isWorkflowPrompt } from "./imageSetWorkflowContracts";
import type { ImageSetReferenceAsset, ImageSetSlotDraft, ImageSetWorkflowContext } from "./imageSetWorkflowTypes";

const root = "11111111-1111-4111-8111-111111111111";
const context = "22222222-2222-4222-8222-222222222222";
const item = "33333333-3333-4333-8333-333333333333";
const id = "44444444-4444-4444-8444-444444444444";
const environment = "e".repeat(64), digest = "a".repeat(64);
const draft: ImageSetSlotDraft = { id, environment, set_id: root, context_id: context, item_id: item, row_version: 2,
  reference_asset_id: null, copy: "", visual_prompt: "", input_sha256: digest,
  selected_prompt_version_id: null, confirmed_prompt_version_id: null };
const reference: ImageSetReferenceAsset = { id, environment, set_id: root, filename: "目标.png", mime_type: "image/png",
  width: 32, height: 48, byte_size: 80, sha256: digest, original_sha256: digest,
  content_url: `/api/image-sets/${root}/reference-assets/${id}/content` };
const ctx: ImageSetWorkflowContext = { id: context, environment, set_id: root, input_sha256: digest, created_at: "2026-12-10T00:00:00Z",
  snapshot: { schema_version: 1, workflow_mode: "reference_guided", language: "zh", source_draft_revision: 2,
    source_root_version: 2, product_assets: [{ asset_id: id, sha256: digest }], product_info_text: "商品", user_supplementary_input: "",
    platform: "Shopee", market: "MY", items: [{ item_id: item, kind: "selling", number: 1, width: 1024, height: 1024 }] } };
const route = `image_sets:${root}:workflow:${context}:${item}:save`;
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });
beforeEach(() => {
  vi.unstubAllGlobals();
  const entries = new Map<string, string>();
  vi.stubGlobal("sessionStorage", { getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => { entries.set(key, value); }, removeItem: (key: string) => entries.delete(key) });
});

describe("reference workflow boundary", () => {
  it("resolves a reused context against the accepted CAS version without rewriting its snapshot", async () => {
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment })).mockRejectedValueOnce(new TypeError("lost receipt"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.createImageSetWorkflowContext(root, 3)).rejects.toThrow("lost receipt");
    const pending = readImageSetIntent(sessionStorage)!;
    const reused = { ...ctx, accepted_root_version: 3 };
    expect(isImageSetIntentResponse(reused, pending)).toBe(true);
    expect(isImageSetIntentResponse({ ...reused, accepted_root_version: 2 }, pending)).toBe(false);
    expect(isImageSetIntentResponse({ ...reused, accepted_root_version: "3" }, pending)).toBe(false);
    expect(isImageSetIntentResponse(ctx, pending)).toBe(false);
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 201, response: reused }));
    expect((await api.resolveImageSetWrite(pending.key)).status).toBe("committed");
    expect(readImageSetIntent(sessionStorage)).toBeNull();
    expect(reused.snapshot.source_root_version).toBe(2);
    expect(fetch.mock.calls.filter(([url, init]) => String(url).endsWith("/workflow-contexts") && init?.method === "POST")).toHaveLength(1);
  });
  it("keeps a confirmation receipt pending unless it confirms the exact requested version", async () => {
    const payload = { expected_draft_id: id, expected_row_version: 2, expected_input_sha256: digest,
      prompt_version_id: item, acknowledge_warnings: true };
    const confirmed = { ...draft, selected_prompt_version_id: item, confirmed_prompt_version_id: item, plan_warnings: [] };
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment })).mockRejectedValueOnce(new TypeError("lost receipt"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.changeImageSetReferencePlan(root, context, item, "plan-confirmations", payload)).rejects.toThrow("lost receipt");
    const pending = readImageSetIntent(sessionStorage)!;
    expect(pending.payloadHash).toBe(await executionPayloadHash(payload));
    expect(isImageSetIntentResponse({ ...confirmed, selected_prompt_version_id: id, confirmed_prompt_version_id: id }, pending)).toBe(false);
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 200, response: confirmed }));
    await api.resolveImageSetWrite(pending.key);
    expect(readImageSetIntent(sessionStorage)).toBeNull();
    expect(fetch.mock.calls.filter(([url]) => String(url).endsWith("/plan-confirmations"))).toHaveLength(1);
  });
  it("validates candidate ownership, model provenance and visible summary before rendering", () => {
    const candidate = { ...draft, slot_draft_id: id, revision_draft_id: null, source: "reference_analysis",
      source_prompt_version_id: null, reference_asset_id: id, rules_version: "reference_rebuild_v1", rules_sha256: digest,
      operation_id: id, attempt_id: id, applicable: true, created_at: "2026-12-11T00:00:00Z",
      document: { language: "zh", copy: "", visual_prompt: "", reference_observations: ["左侧留白"], product_anchors: ["原图依据"] } };
    expect(isWorkflowPrompt(candidate, root, context, item)).toBe(true);
    for (const patch of [{ item_id: id }, { operation_id: null }, { source: "manual" }, { document: { ...candidate.document, copy: "不同文案" } },
      { document: { ...candidate.document, conflicts: [{ private: "bad shape" }] } }]) {
      expect(isWorkflowPrompt({ ...candidate, ...patch }, root, context, item)).toBe(false);
    }
  });
  it("validates complete saved context and unique evidence/slots", () => {
    expect(isWorkflowContext(ctx, root, environment)).toBe(true);
    for (const change of [{ language: "en" }, { product_assets: [] }, { items: [ctx.snapshot.items[0], ctx.snapshot.items[0]] },
      { items: [{ ...ctx.snapshot.items[0], width: 513 }] }, { source_root_version: 0 }]) {
      expect(isWorkflowContext({ ...ctx, snapshot: { ...ctx.snapshot, ...change } }, root, environment)).toBe(false);
    }
    expect(isWorkflowContext({ ...ctx, environment: digest }, root, environment)).toBe(false);
  });
  it("rejects foreign drafts, malformed versions, unsafe preview URLs and configuration", () => {
    expect(isWorkflowDraft(draft, root, context, item, environment)).toBe(true);
    for (const change of [{ set_id: item }, { context_id: id }, { item_id: id }, { environment: digest },
      { row_version: 0 }, { copy: null }, { input_sha256: "" }, { confirmed_prompt_version_id: id }]) {
      expect(isWorkflowDraft({ ...draft, ...change }, root, context, item, environment)).toBe(false);
    }
    expect(isWorkflowReference(reference, root, environment)).toBe(true);
    expect(isWorkflowReference({ ...reference, content_url: "https://example.test/private" }, root)).toBe(false);
    expect(isWorkflowCapabilities({ reference_guided_enabled: "true" })).toBe(false);
  });
  it("checks exact draft identity, accepted source version and original upload hash", async () => {
    const pending = await beginImageSetIntent(sessionStorage, environment, route, { expected_draft_id: id, expected_row_version: 2, copy: "" });
    expect(isImageSetIntentResponse(draft, pending)).toBe(true);
    expect(isImageSetIntentResponse({ ...draft, id: item }, pending)).toBe(false);
    expect(isImageSetIntentResponse({ ...draft, row_version: 1 }, pending)).toBe(false);
    expect(isImageSetIntentResponse(ctx, { ...pending, route: `image_sets:${root}:workflow-contexts`, expected: { sourceRootVersion: 3 } })).toBe(false);
    expect(isImageSetIntentResponse(reference, { ...pending, route: `image_sets:${root}:reference-assets`, expected: { originalSha256: environment } })).toBe(false);
    sessionStorage.setItem(imageSetIntentKey, JSON.stringify({ ...pending, expected: { minimumVersion: "2" } }));
    expect(() => readImageSetIntent(sessionStorage)).toThrow("提交记录不可用");
  });
  it("recovers an upload whose response was lost without uploading or binding again", async () => {
    const file = new File(["file bytes"], "目标.png", { type: "image/png" });
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment })).mockRejectedValueOnce(new TypeError("response lost"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.uploadImageSetReference(root, file)).rejects.toThrow("response lost");
    const pending = readImageSetIntent(sessionStorage)!;
    const [, init] = fetch.mock.calls[1];
    expect(init.body).toBeInstanceOf(FormData);
    expect(init.body.get("image").name).toBe(file.name);
    expect(init.headers["Content-Type"]).toBeUndefined();
    expect(init.credentials).toBe("include");
    expect(init.headers["X-Image-Set-Environment"]).toBe(environment);
    expect(pending.payloadHash).toBe(await executionPayloadHash({ image: { filename: file.name, mime_type: file.type,
      byte_size: file.size, sha256: pending.expected!.originalSha256 } }));
    const received = { ...reference, original_sha256: pending.expected!.originalSha256 };
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 201, response: received }));
    const outcome = await api.resolveImageSetWrite();
    expect(outcome.status).toBe("committed");
    if (outcome.status !== "committed") throw new Error("Missing committed upload receipt");
    expect(outcome.response).toEqual(received);
    expect(readImageSetIntent(sessionStorage)).toBeNull();
    expect(fetch.mock.calls.filter(([url]) => String(url).endsWith("/reference-assets"))).toHaveLength(1);
  });
  it("keeps ambiguous receipts pending and preserves supplied drafts on CAS rejection", async () => {
    const input = { expected_draft_id: id, expected_row_version: 1, reference_asset_id: id, copy: "保留本地稿" };
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment }))
      .mockResolvedValueOnce(json({ ...draft, item_id: id }));
    vi.stubGlobal("fetch", fetch);
    await expect(api.saveImageSetSlotDraft(root, context, item, input)).rejects.toThrow("响应不完整");
    const pending = readImageSetIntent(sessionStorage)!;
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 200, response: { ...draft, environment: digest } }));
    await expect(api.resolveImageSetWrite()).rejects.toThrow("尚未核验");
    expect(readImageSetIntent(sessionStorage)?.key).toBe(pending.key);
    fetch.mockResolvedValueOnce(json({ status: "closed" }));
    await api.resolveImageSetWrite();
    fetch.mockResolvedValueOnce(json({ environment })).mockResolvedValueOnce(json({ detail: "版本冲突" }, 409));
    await expect(api.saveImageSetSlotDraft(root, context, item, input)).rejects.toThrow("版本冲突");
    expect(input).toEqual({ expected_draft_id: id, expected_row_version: 1, reference_asset_id: id, copy: "保留本地稿" });
    expect(readImageSetIntent(sessionStorage)).toBeNull();
  });
  it("does not submit an upload when file selection was cancelled", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    await expect(api.uploadImageSetReference(root, null)).rejects.toThrow("先选择目标图");
    expect(fetch).not.toHaveBeenCalled();
    expect(readImageSetIntent(sessionStorage)).toBeNull();
  });
});
