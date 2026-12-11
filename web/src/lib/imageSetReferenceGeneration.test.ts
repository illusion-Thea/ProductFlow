import { describe, expect, it } from "vitest";
import { beginImageSetIntent, isImageSetIntentResponse, readImageSetIntents } from "./imageSetIntent";
import { isGeneration } from "./imageSetGenerationContracts";
import { isReferenceGenerationPreflight, isReferenceGenerationReceipt } from "./imageSetReferenceGeneration";

const id = (n: number) => `${String(n).padStart(8, "0")}-1111-4111-8111-111111111111`;
const environment = "a".repeat(64), digest = "b".repeat(64);
const root = id(1), context = id(2), item = id(3);
const route = `image_sets:${root}:workflow:${context}:${item}:generate`;
const generation = { id: id(7), image_set_id: root, context_id: context, workflow_mode: "reference_guided", plan_version_id: null,
  language: "zh", kind: "whole", source_composite_id: null, confirmation_mode: "per_slot", row_version: 1, status_version: 2,
  state: "active", cancel_requested: false, items: [{ id: id(8), item_id: item, row_version: 2, render_mode: "native",
    copy: "", prompt: "商品", purpose: "selling-1", width: 800, height: 800, layout: null, selection_version: 0,
    operation: { id: id(9), row_version: 1, state: "queued" }, composite: null, current_composite: null }] };
const receipt = { environment, set_id: root, context_id: context, item_id: item, draft_id: id(4), accepted_draft_version: 3,
  prompt_version_id: id(5), input_sha256: digest, operation_id: id(9), generation_item_id: id(8), generation };
const payload = { expected_draft_id: id(4), expected_row_version: 3, expected_input_sha256: "c".repeat(64),
  prompt_version_id: id(5), selected_asset_ids: [id(6)], preflight_sha256: digest };
function storage() { const values = new Map<string, string>(); return {
  getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value); },
  removeItem: (key: string) => { values.delete(key); },
}; }

describe("reference image admission contracts", () => {
  it("accepts a planless reference round and rejects mixed source modes", () => {
    expect(isGeneration(generation)).toBe(true);
    expect(isGeneration({ ...generation, plan_version_id: id(10) })).toBe(false);
    expect(isGeneration({ ...generation, workflow_mode: "planned" })).toBe(false);
    expect(isReferenceGenerationReceipt(receipt, root, context, item, environment)).toBe(true);
    expect(isReferenceGenerationReceipt({ ...receipt, operation_id: id(10) }, root, context, item, environment)).toBe(false);
  });
  it("recovers only the exact accepted plan, draft, hash, operation and slot", async () => {
    const saved = await beginImageSetIntent(storage(), environment, route, payload);
    expect(isImageSetIntentResponse(receipt, saved)).toBe(true);
    for (const patch of [{ draft_id: id(10) }, { accepted_draft_version: 4 }, { prompt_version_id: id(10) },
      { input_sha256: "0".repeat(64) }, { context_id: id(10) }, { item_id: id(10) }, { generation_item_id: id(10) }]) {
      expect(isImageSetIntentResponse({ ...receipt, ...patch }, saved)).toBe(false);
    }
  });
  it("locks uncertain first creation but keeps later independent slots writable", async () => {
    const later = storage();
    await beginImageSetIntent(later, environment, route, payload, { rootId: root, contextId: context, itemId: item, group: "image" });
    await beginImageSetIntent(later, environment, route.replace(item, id(11)), payload,
      { rootId: root, contextId: context, itemId: id(11), group: "image" });
    expect(readImageSetIntents(later)).toHaveLength(2);
    await expect(beginImageSetIntent(later, environment, route, payload,
      { rootId: root, contextId: context, itemId: item, group: "image" })).rejects.toThrow();
    const first = storage();
    await beginImageSetIntent(first, environment, route, payload);
    await expect(beginImageSetIntent(first, environment, route.replace(item, id(11)), payload,
      { rootId: root, contextId: context, itemId: id(11), group: "image" })).rejects.toThrow();
  });
  it("validates actual image count, byte summary and primary evidence", () => {
    const preview = { ...receipt, draft_row_version: 3, compiled_prompt: "完整画面", copy: "", language: "zh", model: "mock",
      compiler_version: "reference_rebuild_v1", width: 800, height: 800, is_mock: true, has_uncertain_request: false,
      image_count: 1, image_total_bytes: 120,
      images: [{ asset_id: id(6), sha256: digest, width: 32, height: 48, byte_size: 120, primary: true }] };
    expect(isReferenceGenerationPreflight(preview, root, context, item, environment)).toBe(true);
    expect(isReferenceGenerationPreflight({ ...preview, has_uncertain_request: true }, root, context, item, environment)).toBe(true);
    for (const invalid of [undefined, null, "false", 0]) {
      expect(isReferenceGenerationPreflight({ ...preview, has_uncertain_request: invalid }, root, context, item, environment)).toBe(false);
    }
    expect(isReferenceGenerationPreflight({ ...preview, image_count: 2 }, root, context, item, environment)).toBe(false);
    expect(isReferenceGenerationPreflight({ ...preview, image_total_bytes: 121 }, root, context, item, environment)).toBe(false);
    expect(isReferenceGenerationPreflight({ ...preview, images: [{ ...preview.images[0], primary: false }] }, root, context, item, environment)).toBe(false);
  });
});
