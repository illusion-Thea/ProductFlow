import { describe, expect, it } from "vitest";
import type { ImageSetSlotDraft } from "../../../lib/imageSetWorkflowTypes";
import { retryAcknowledged, draftInput, needsManualPlanSave, restoreWorkflowDraft, shouldPollWorkflow, workflowDraftKey, workflowProgress } from "./workflowState";

const server: ImageSetSlotDraft = { environment: "a".repeat(64), set_id: "root", context_id: "context", item_id: "slot",
  id: "draft", row_version: 2, reference_asset_id: null, copy: "服务器文案", visual_prompt: "服务器提示词",
  input_sha256: "b".repeat(64), selected_prompt_version_id: null, confirmed_prompt_version_id: null };

describe("slot draft and displayed steps", () => {
  it("allows unchanged text to be saved after reference replacement without treating confirmation as dirty", () => {
    expect(needsManualPlanSave(server)).toBe(false);
    const replaced = { ...server, reference_asset_id: "new-reference" };
    expect(needsManualPlanSave(replaced)).toBe(true);
    expect(needsManualPlanSave({ ...replaced, copy: "", visual_prompt: "" })).toBe(false);
    expect(needsManualPlanSave({ ...replaced, selected_prompt_version_id: "manual" })).toBe(false);
    expect(needsManualPlanSave({ ...replaced, selected_prompt_version_id: "manual", confirmed_prompt_version_id: "manual" })).toBe(false);
  });
  it("retains dirty text and its original CAS version after refresh and newer server edits", () => {
    const local = { ...draftInput(server), copy: "本地长文\n".repeat(300), prompt: "", dirty: true };
    expect(restoreWorkflowDraft(JSON.stringify(local), { ...server, row_version: 3 })).toEqual(local);
    expect(restoreWorkflowDraft(JSON.stringify({ ...local, draftId: "other" }), server)).toEqual(draftInput(server));
    expect(restoreWorkflowDraft("{damaged", server)).toEqual(draftInput(server));
  });
  it("isolates backups by environment, context, slot and draft", () => {
    const keys = [workflowDraftKey("e", "r", "c", "i", "d"), workflowDraftKey("e2", "r", "c", "i", "d"),
      workflowDraftKey("e", "r", "c2", "i", "d"), workflowDraftKey("e", "r", "c", "i2", "d"), workflowDraftKey("e", "r", "c", "i", "d2")];
    expect(new Set(keys).size).toBe(keys.length);
  });
  it("uses persisted selection and confirmation for completion, never the expanded heading", () => {
    expect(workflowProgress(server)).toBe(0);
    expect(workflowProgress({ ...server, reference_asset_id: "reference", selected_prompt_version_id: "candidate" })).toBe(1);
    expect(workflowProgress({ ...server, reference_asset_id: "reference", selected_prompt_version_id: "candidate", confirmed_prompt_version_id: "candidate" })).toBe(2);
    expect(workflowProgress({ ...server, reference_asset_id: "new-reference" }, undefined, false, false)).toBe(0);
    expect(workflowProgress({ ...server, reference_asset_id: "reference" }, undefined, false, true)).toBe(1);
    expect(workflowProgress(server, undefined, false, true)).toBe(0);
    expect(shouldPollWorkflow()).toBe(false);
  });
});

it("passes earlier risks only on explicitly confirmed retries", () => {
  expect(retryAcknowledged("retry", "failed", true)).toBe(true);
  expect(retryAcknowledged("retry", "failed", false)).toBe(false);
  expect(retryAcknowledged("retry", "unknown", false)).toBe(true);
  expect(retryAcknowledged("cancel", "unknown", true)).toBe(false);
});
