import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import type { ImageSetRevisionDraft } from "../../../lib/types";
import { matchesRevisionSave, recoverWorkflowRevision, restoreRevisionInput, revisionInput, workflowRevisionPointer } from "./revisionDraftState";

const draft = { row_version: 4, prompt: "服务器修改词", copy: "准确文案", natural_language_feedback: "只改背景",
  selected_asset_ids: ["primary"], assets: [{ id: "primary" }, { id: "extra" }] } as ImageSetRevisionDraft;

describe("revision draft restoration", () => {
  it("retains unsaved feedback, wording and explicit images across a conflicting server version", () => {
    const local = { ...revisionInput(draft), baseVersion: 3, dirty: true, prompt: "未保存修改", copy: "新的准确文字",
      natural_language_feedback: "只改文字", selected_asset_ids: ["primary", "extra"] };
    expect(restoreRevisionInput(JSON.stringify(local), draft)).toEqual(local);
    expect(restoreRevisionInput(JSON.stringify({ ...local, dirty: false }), draft)).toEqual(revisionInput(draft));
  });
  it("rejects corrupted or substituted original selections", () => {
    for (const selected_asset_ids of [[], ["extra"], ["primary", "unrelated"], ["primary", "primary"]]) {
      expect(restoreRevisionInput(JSON.stringify({ ...revisionInput(draft), dirty: true, selected_asset_ids }), draft))
        .toEqual(revisionInput(draft));
    }
    expect(restoreRevisionInput("{invalid", draft)).toEqual(revisionInput(draft));
  });
});

it("reconciles only matching saved fields and never overwrites a newer local edit", () => {
  const saved = { ...draft, selected_asset_ids: ["primary", "a", "b"] };
  const input = { ...revisionInput(saved), baseVersion: 3, dirty: true, selected_asset_ids: ["primary", "b", "a"] };
  expect(matchesRevisionSave(input, saved)).toBe(true);
  expect(matchesRevisionSave({ ...input, baseVersion: 4 }, saved)).toBe(true);
  for (const changed of [{ prompt: "新提示词" }, { copy: "" }, { natural_language_feedback: "新反馈" },
    { selected_asset_ids: ["primary", "a"] }, { baseVersion: 5 }]) {
    expect(matchesRevisionSave({ ...input, ...changed }, saved)).toBe(false);
  }
});

it("keeps newer local edits, an unrelated pointer and newer server data during PATCH recovery", () => {
  const cache = new QueryClient();
  const storage = new Map<string, string>();
  vi.stubGlobal("sessionStorage", { getItem: (key: string) => storage.get(key), setItem: storage.set.bind(storage) });
  try {
    const saved = { ...draft, id: "r1", image_set_id: "set", context_id: "context", item_id: "item" };
    const intent = { key: "key", environment: "env", route: "image_sets:set:image-revisions:r1:update", payloadHash: "hash" };
    const pointer = workflowRevisionPointer("env", "set", "context", "item");
    const key = `${pointer}:r1`;
    storage.set(pointer, "r2");
    const local = { ...revisionInput(saved), baseVersion: 3, dirty: true };
    const changed = JSON.stringify({ ...local, copy: "新编辑" });
    storage.set(key, changed);
    expect(recoverWorkflowRevision(cache, intent, saved)).toBeUndefined();
    expect(storage.get(key)).toBe(changed);
    expect(storage.get(pointer)).toBe("r2");
    storage.set(key, JSON.stringify(local));
    expect(recoverWorkflowRevision(cache, intent, saved)).toBe("r1");
    expect(storage.get(key)).toBe(JSON.stringify(revisionInput(saved)));
    const newer = { ...saved, row_version: 5, copy: "新版本" };
    const queryKey = ["image-set-revision", "set", "r1"];
    cache.setQueryData(queryKey, newer);
    storage.set(key, JSON.stringify(local));
    expect(recoverWorkflowRevision(cache, intent, saved)).toBeUndefined();
    expect(cache.getQueryData(queryKey)).toEqual(newer);
    expect(storage.get(key)).toBe(JSON.stringify(local));
  } finally {
    vi.unstubAllGlobals();
    cache.clear();
  }
});
