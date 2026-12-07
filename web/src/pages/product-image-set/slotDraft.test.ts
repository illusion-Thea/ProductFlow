import { describe, expect, it } from "vitest";
import { readSlotDraft, slotDraftKey, slotDraftState } from "./slotDraft";

describe("per-slot editing", () => {
  it("isolates edits between roots, rounds and positions, including empty copy", () => {
    expect(new Set([slotDraftKey("a", "r", "p"), slotDraftKey("b", "r", "p"),
      slotDraftKey("a", "s", "p"), slotDraftKey("a", "r", "q")]).size).toBe(4);
    expect(readSlotDraft('{"version":1,"copy":"","prompt":"商品原图"}')?.copy).toBe("");
    expect(() => readSlotDraft('{"version":0,"copy":"","prompt":""}')).toThrow();
    expect(() => readSlotDraft("corrupt")).toThrow();
  });
  it("keeps conflicting edits, but reconciles a lost save response with identical server content", () => {
    const draft = { version: 1, copy: "", prompt: "保留我的编辑" };
    const current = { version: 2, copy: "另一个编辑", prompt: "另一个提示词" };
    expect(slotDraftState(draft, current)).toEqual({ dirty: true, conflict: true, input: draft });
    const saved = { ...draft, version: 2 };
    expect(slotDraftState(draft, saved)).toEqual({ dirty: false, conflict: false, input: saved });
  });
});
