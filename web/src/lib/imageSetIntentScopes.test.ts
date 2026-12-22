import { workflowReceiptOwner } from "./imageSetIntentScope";
import { describe, expect, it } from "vitest";
import { beginImageSetIntent, clearImageSetIntent, imageSetIntentKey, imageSetIntentsKey, readImageSetIntents } from "./imageSetIntent";

const root = "11111111-1111-4111-8111-111111111111";
const context = "22222222-2222-4222-8222-222222222222";
const one = "33333333-3333-4333-8333-333333333333", two = "44444444-4444-4444-8444-444444444444";
const route = (slot: string, action = "analyses") => `image_sets:${root}:workflow:${context}:${slot}:${action}`;
function store() {
  const rows = new Map<string, string>();
  return { getItem: (k: string) => rows.get(k) ?? null, setItem: (k: string, v: string) => { rows.set(k, v); },
    removeItem: (k: string) => { rows.delete(k); } };
}

describe("independent slot submission intents", () => {
  it("reserves independent slots across asynchronous hashing and retains exact unresolved keys", async () => {
    const storage = store();
    const [a, b] = await Promise.all([beginImageSetIntent(storage, "env", route(one), {}), beginImageSetIntent(storage, "env", route(two), {})]);
    expect(readImageSetIntents(storage).map((v) => v.key).sort()).toEqual([a.key, b.key].sort());
    await expect(beginImageSetIntent(storage, "env", route(one, "save"), {})).rejects.toThrow("尚未核验");
    await expect(beginImageSetIntent(storage, "env", `image_sets:${root}:workflow-contexts`, {})).rejects.toThrow("尚未核验");
    clearImageSetIntent(storage, a.key);
    expect(readImageSetIntents(storage).map((v) => v.key)).toEqual([b.key]);
    const c = await beginImageSetIntent(storage, "env", route(one), {});
    clearImageSetIntent(storage, a.key);
    expect(readImageSetIntents(storage).map((v) => v.key)).toEqual([b.key, c.key]);
  });
  it("retains old format until resolution and prevents dependent submissions", async () => {
    const storage = store();
    const old = { key: "old-key", route: `image_sets:${root}:planning`, environment: "env", payloadHash: "original" };
    const raw = JSON.stringify(old);
    storage.setItem(imageSetIntentKey, raw);
    await expect(beginImageSetIntent(storage, "env", route(one), {})).rejects.toThrow("尚未核验");
    expect(storage.getItem(imageSetIntentKey)).toBe(raw);
    expect(readImageSetIntents(storage)).toEqual([old]);
    clearImageSetIntent(storage, "another-key");
    expect(storage.getItem(imageSetIntentKey)).toBe(raw);
    clearImageSetIntent(storage, old.key);
    await beginImageSetIntent(storage, "env", route(one), {});
    expect(storage.getItem(imageSetIntentKey)).toBeNull();
  });
  it("blocks a first-round/shared unknown while another environment remains independent", async () => {
    const storage = store();
    await beginImageSetIntent(storage, "env", route(one, "generate"), {});
    await expect(beginImageSetIntent(storage, "env", route(two), {})).rejects.toThrow("尚未核验");
    await beginImageSetIntent(storage, "other-env", route(two), {});
    expect(readImageSetIntents(storage)).toHaveLength(2);
  });
  it("scopes reference upload to its target slot and refuses malformed collection without erasing it", async () => {
    const storage = store();
    await beginImageSetIntent(storage, "env", `image_sets:${root}:reference-assets`, {},
      { rootId: root, contextId: context, itemId: one, group: "preparation" });
    await beginImageSetIntent(storage, "env", route(two), {});
    await expect(beginImageSetIntent(storage, "env", route(one), {})).rejects.toThrow("尚未核验");
    storage.setItem(imageSetIntentsKey, '{"damaged":true}');
    expect(() => clearImageSetIntent(storage, "any")).toThrow("记录不可用");
    expect(storage.getItem(imageSetIntentsKey)).toBe('{"damaged":true}');
  });
  it("preserves records whose persisted scope disagrees with their request route", async () => {
    const storage = store();
    const intent = await beginImageSetIntent(storage, "env", route(one), {});
    for (const scope of [{ ...intent.scope!, itemId: two }, { ...intent.scope!, group: "image" }]) {
      const raw = JSON.stringify([{ ...intent, scope }]);
      storage.setItem(imageSetIntentsKey, raw);
      expect(() => readImageSetIntents(storage)).toThrow();
      expect(storage.getItem(imageSetIntentsKey)).toBe(raw);
    }
  });
});

it("uses the receipt route to separate recovery from mutual exclusion", () => {
  const prep = { rootId: root, itemId: one, contextId: context, group: "preparation" as const };
  expect(workflowReceiptOwner(`image_sets:${root}:reference-assets`, prep)).toBe("preparation");
  expect(workflowReceiptOwner(route(one, "save"), prep)).toBe("preparation");
  expect(workflowReceiptOwner(`image_sets:${root}:composites:${two}:image-revisions`, prep)).toBe("revision");
  expect(workflowReceiptOwner(`image_sets:${root}:image-revisions:${two}:confirm`, { ...prep, group: "image" })).toBe("revision");
  expect(workflowReceiptOwner(route(one, "generate"), { ...prep, group: "shared" })).toBe("image");
  expect(workflowReceiptOwner(route(one))).toBe("shared");
});
