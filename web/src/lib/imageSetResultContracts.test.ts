import { describe, expect, it } from "vitest";
import { isImageSetWriteResponse } from "./imageSetIntent";
import type { ImageSetComposite, ImageSetRevisionDraft, ImageSetSelection } from "./imageSetGenerationTypes";
import { manualLayout } from "../pages/product-image-set/overlayLayout";

const composite: ImageSetComposite = { id: "composite", item_id: "item", generation_id: "round", generation_item_id: "position",
  copy: "", sha256: "a".repeat(64), preview_url: "/preview", download_url: "/download", prompt: "历史画面", base_artifact_id: "base",
  language: "zh", layout: manualLayout(800, 800), version_no: 1, width: 800, height: 800, is_late: false,
  created_at: "2026-12-02T00:00:00Z", byte_size: 1234,
  feedback: "adopted", feedback_version: 1, feedback_actor: null, feedback_updated_at: null };
const selection: ImageSetSelection = { image_set_id: "root", generation_id: "round", generation_item_id: "position",
  composite_id: "composite", row_version: 1, actor_label: null, updated_at: null };
const draft: ImageSetRevisionDraft = { id: "draft", image_set_id: "root", source_composite: composite,
  source_base_url: "/base", row_version: 2, prompt: "新背景", assets: [{ id: "original", name: "原图", primary: true,
    preview_url: "/original", width: 800, height: 800 }], selected_asset_ids: ["original"], input_max_count: 6,
  model: "mock", is_mock: true, creates_new_round: false, has_uncertain_request: false,
  input_sha256: "a".repeat(64), preflight: { ready: true }, accepted_operation_id: null };

describe("image-set result write receipts", () => {
  it("accepts native posters without fake layers and requires editable copy in native revision receipts", () => {
    const route = "image_sets:root:composites:composite:image-revisions";
    const native = { ...composite, render_mode: "native", layout: null, base_artifact_id: null };
    const revised = { ...draft, source_composite: native, copy: "Judul\nLabel" };
    expect(isImageSetWriteResponse(revised, route)).toBe(true);
    expect(isImageSetWriteResponse({ ...revised, copy: undefined }, route)).toBe(false);
    expect(isImageSetWriteResponse({ ...revised, source_composite: { ...native, layout: composite.layout } }, route)).toBe(false);
    expect(isImageSetWriteResponse({ ...revised, source_composite: { ...native, render_mode: "unknown" } }, route)).toBe(false);
    expect(isImageSetWriteResponse({ ...revised, source_composite: { ...native, base_artifact_id: "fictional" } }, route)).toBe(false);
  });
  it("keeps uncertainty for wrong source/draft/owner and malformed historical evidence", () => {
    const route = "image_sets:root:composites:composite:image-revisions";
    expect(isImageSetWriteResponse(draft, route)).toBe(true);
    expect(isImageSetWriteResponse(draft, "image_sets:root:image-revisions:draft:preflight")).toBe(true);
    expect(isImageSetWriteResponse(draft, "image_sets:other:image-revisions:draft:update")).toBe(false);
    expect(isImageSetWriteResponse(draft, "image_sets:root:image-revisions:other:update")).toBe(false);
    expect(isImageSetWriteResponse({ ...draft, source_composite: { ...composite, id: "wrong" } }, route)).toBe(false);
    for (const selected_asset_ids of [[], ["foreign"], ["original", "original"]]) {
      expect(isImageSetWriteResponse({ ...draft, selected_asset_ids }, route)).toBe(false);
    }
    expect(isImageSetWriteResponse({ ...draft, assets: [{ ...draft.assets[0], primary: false }] }, route)).toBe(false);
  });
  it("binds accepted revision operation and target round without replacing root drafts", () => {
    const route = "image_sets:root:image-revisions:draft:confirm";
    const accepted = { operation_id: "op", generation_id: "round", draft: { ...draft, accepted_operation_id: "op" } };
    expect(isImageSetWriteResponse(accepted, route)).toBe(true);
    expect(isImageSetWriteResponse({ ...accepted, operation_id: "other" }, route)).toBe(false);
    expect(isImageSetWriteResponse({ ...accepted, generation_id: "other" }, route)).toBe(false);
    const newRound = { ...accepted, draft: { ...accepted.draft, creates_new_round: true } };
    expect(isImageSetWriteResponse(newRound, route)).toBe(false);
    expect(isImageSetWriteResponse({ ...newRound, generation_id: "new-round" }, route)).toBe(true);
    expect(isImageSetWriteResponse(accepted, "image_sets:root:update")).toBe(false);
  });
  it("rejects cross-round choices and feedback revocations that retain the revoked current image", () => {
    const route = "image_sets:root:composites:composite:feedback";
    expect(isImageSetWriteResponse({ composite, selection }, route)).toBe(true);
    const discarded = { ...composite, feedback: "discarded" };
    expect(isImageSetWriteResponse({ composite: discarded, selection }, route)).toBe(false);
    expect(isImageSetWriteResponse({ composite: discarded, selection: { ...selection, composite_id: null } }, route)).toBe(true);
    expect(isImageSetWriteResponse({ composite, selection: { ...selection, generation_id: "other" } }, route)).toBe(false);
    expect(isImageSetWriteResponse(selection, "image_sets:root:generations:round:items:position:selection")).toBe(true);
    expect(isImageSetWriteResponse(selection, "image_sets:root:generations:other:items:position:selection")).toBe(false);
    expect(isImageSetWriteResponse(selection, "image_sets:root:generations:round:items:other:selection")).toBe(false);
  });
});
