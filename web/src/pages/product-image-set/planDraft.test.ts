import { describe, expect, it } from "vitest";
import type { ImageSetPlanField, ImageSetPlanVersion } from "../../lib/types";
import { createDraft } from "./model";
import { editPlanField, planCacheKey, readPlanEditor, visiblePlans } from "./planDraft";

const field = (text: string): ImageSetPlanField => ({ text, user_locked: false, origin: "ai", sources: [], unknowns: ["背部未知"] });
const version: ImageSetPlanVersion = {
  id: "old-plan", language: "zh", parent_version_id: null, source: "ai", operation_id: "operation",
  input_revision: 1, input_hash: "old-input", schema_version: 1, created_at: "2026-12-02T00:00:00Z",
  document: { language: "zh", items: [
    { kind: "selling", number: 1, purpose: field("用途"), copy: field("初始文案"), prompt: field("提示词") },
    { kind: "detail", number: 4, purpose: field("细节用途"), copy: field("细节文案"), prompt: field("细节提示词") },
  ] }, suggestions: null,
};

describe("plan draft preservation", () => {
  it("keeps an explicitly cleared value protected across reload and count changes", () => {
    const draft = createDraft();
    const target = visiblePlans(draft, version, null).at(-1)!;
    const edited = editPlanField(null, version, target, "copy", "");
    const restored = readPlanEditor(JSON.stringify(edited))!;
    draft.groups.detail = false;
    expect(visiblePlans(draft, version, restored)).toHaveLength(6);
    draft.groups.detail = true;
    const item = visiblePlans(draft, version, restored).at(-1)!;
    expect(item.copy).toBe("");
    expect(item.fields.copy.user_locked).toBe(true);
    expect(item.fields.copy.unknowns).toEqual(["背部未知"]);
    expect(version.document.items[1].copy.text).toBe("细节文案");
  });
  it("releases only the requested field and preserves the base version through newer server data", () => {
    const draft = createDraft();
    const first = visiblePlans(draft, version, null)[0];
    const local = editPlanField(null, version, first, "purpose", "我的用途");
    const next = editPlanField(local, version, visiblePlans(draft, version, local)[0], "copy", "我的文案");
    const released = editPlanField(next, version, visiblePlans(draft, version, next)[0], "copy", "我的文案", true);
    const changedServer = { ...version, id: "newer-plan" };
    const visible = visiblePlans(draft, changedServer, released)[0];
    expect(visible.fields.purpose.user_locked).toBe(true);
    expect(visible.fields.copy.user_locked).toBe(false);
    expect(released.basePlanId).toBe("old-plan");
    expect(released.edits["selling-1"].release_fields).toEqual(["copy"]);
  });
  it("keeps root/language drafts separate and rejects malformed local data", () => {
    expect(new Set([planCacheKey("one", "zh"), planCacheKey("one", "ms"), planCacheKey("two", "zh")]).size).toBe(3);
    expect(() => readPlanEditor('{"base":[],"basePlanId":null,"edits":{"bad":{"kind":"selling","number":true}}}')).toThrow();
    expect(() => readPlanEditor("{invalid")).toThrow();
    const damaged = { basePlanId: version.id, base: structuredClone(version.document.items), edits: {} };
    damaged.base[0].copy.sources = [{ kind: "user_input", explanation: "missing references" }] as never;
    expect(() => readPlanEditor(JSON.stringify(damaged))).toThrow();
  });
});
