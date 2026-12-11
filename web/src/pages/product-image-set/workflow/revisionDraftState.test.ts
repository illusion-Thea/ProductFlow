import { describe, expect, it } from "vitest";
import type { ImageSetRevisionDraft } from "../../../lib/types";
import { restoreRevisionInput, revisionInput } from "./revisionDraftState";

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
