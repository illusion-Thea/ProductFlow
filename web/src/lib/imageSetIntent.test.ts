import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";
import { createDraft } from "../pages/product-image-set/model";
import { beginImageSetIntent, clearImageSetIntent, readImageSetIntent } from "./imageSetIntent";
import { executionPayloadHash } from "./executionIntent";
import type { ImageSetDetail, ImageSetPlanResponse } from "./types";

function storage() {
  const values = new Map<string, string>();
  return { getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); }, removeItem: (key: string) => { values.delete(key); } };
}
beforeEach(() => { vi.unstubAllGlobals(); vi.stubGlobal("sessionStorage", storage()); });
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });

describe("image-set uncertain writes", () => {
  it("preserves the original key after a lost response and only resolves that receipt", async () => {
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment: "isolated" }))
      .mockRejectedValueOnce(new TypeError("lost response"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.saveImageSet(createDraft())).rejects.toThrow("lost response");
    const intent = readImageSetIntent(sessionStorage)!;
    const [path, init] = fetch.mock.calls[1];
    expect(path).toBe("/api/image-sets");
    expect(init.credentials).toBe("include");
    expect(init.headers["Idempotency-Key"]).toBe(intent.key);
    expect(init.headers["Content-Type"]).toBe("application/json");
    fetch.mockResolvedValueOnce(json({ environment: "isolated" }));
    await expect(api.saveImageSet(createDraft())).rejects.toThrow("尚未核验");
    expect(fetch.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
    fetch.mockResolvedValueOnce(json({ status: "closed" }));
    expect(await api.resolveImageSetWrite()).toEqual({ status: "closed" });
    expect(fetch.mock.calls.at(-1)?.[0]).toBe(`/api/image-sets/requests/${intent.key}/resolve`);
    expect(readImageSetIntent(sessionStorage)).toBeNull();
  });
  it("retains an uncertain or malformed resolution and fences a stale callback", async () => {
    const intent = await beginImageSetIntent(sessionStorage, "isolated", "image_sets:create", {});
    const fetch = vi.fn().mockResolvedValueOnce(json({ status: "committed", response_status: 201, response: {} }))
      .mockRejectedValueOnce(new Error("connection lost"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.resolveImageSetWrite()).rejects.toThrow();
    await expect(api.resolveImageSetWrite()).rejects.toThrow();
    expect(readImageSetIntent(sessionStorage)?.key).toBe(intent.key);
    clearImageSetIntent(sessionStorage, "different-key");
    expect(readImageSetIntent(sessionStorage)?.key).toBe(intent.key);
  });
  it("does not reserve two keys across asynchronous hashing", async () => {
    const results = await Promise.allSettled([
      beginImageSetIntent(sessionStorage, "isolated", "image_sets:create", {}),
      beginImageSetIntent(sessionStorage, "isolated", "image_sets:create", {}),
    ]);
    expect(results.filter((item) => item.status === "fulfilled")).toHaveLength(1);
  });
  it("resolves a lost plan save without repeating it and hashes the exact expected head and release fields", async () => {
    const record = { id: "root", row_version: 2, draft: createDraft() } as ImageSetDetail;
    const saved: ImageSetPlanResponse = { image_set_id: "root", language: "zh", row_version: 3,
      current_input_hash: "digest", stale: false, version: null };
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment: "isolated" }))
      .mockRejectedValueOnce(new TypeError("lost plan receipt"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.saveImageSetPlan(record, "previous", [{ kind: "selling", number: 1,
      purpose: "用途", copy: "", prompt: "提示词", release_fields: ["copy"] }])).rejects.toThrow("lost plan receipt");
    const intent = readImageSetIntent(sessionStorage)!;
    expect(intent.route).toBe("image_sets:root:plans");
    const payload = JSON.parse(fetch.mock.calls[1][1].body);
    expect(payload.expected_plan_id).toBe("previous");
    expect(payload.edits.items[0].release_fields).toEqual(["copy"]);
    expect(intent.payloadHash).toBe(await executionPayloadHash(payload));
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 200, response: saved }));
    expect((await api.resolveImageSetWrite()).status).toBe("committed");
    expect(readImageSetIntent(sessionStorage)).toBeNull();
    expect(fetch.mock.calls.filter(([url]) => url === "/api/image-sets/root/plans")).toHaveLength(1);
  });
  it("resolves an unknown version selection without selecting again or issuing planning", async () => {
    const record = { id: "root", row_version: 4, draft: createDraft() } as ImageSetDetail;
    const fetch = vi.fn().mockResolvedValueOnce(json({ environment: "isolated" }))
      .mockRejectedValueOnce(new TypeError("lost selection receipt"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.selectImageSetPlan(record, "old-head", "candidate")).rejects.toThrow("lost selection receipt");
    const intent = readImageSetIntent(sessionStorage)!;
    expect(intent.route).toBe("image_sets:root:plan-selection");
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
      expected_row_version: 4, expected_plan_id: "old-head", selected_version_id: "candidate",
    });
    const saved: ImageSetPlanResponse = { image_set_id: "root", language: "zh", row_version: 5,
      current_input_hash: "digest", stale: false, version: null };
    fetch.mockResolvedValueOnce(json({ status: "committed", response_status: 200, response: saved }));
    expect((await api.resolveImageSetWrite()).status).toBe("committed");
    expect(readImageSetIntent(sessionStorage)).toBeNull();
    expect(fetch.mock.calls.filter(([url]) => url === "/api/image-sets/root/plan-selection")).toHaveLength(1);
    expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/planning"))).toBe(false);
  });
});
