import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";
import { createDraft } from "../pages/product-image-set/model";
import { beginImageSetIntent, clearImageSetIntent, readImageSetIntent } from "./imageSetIntent";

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
});
