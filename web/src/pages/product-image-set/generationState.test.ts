import { describe, expect, it } from "vitest";
import { isImageSetWriteResponse } from "../../lib/imageSetIntent";
import type { ImageSetGeneration, ImageSetGenerationStatus, ImageSetImageOperation } from "../../lib/types";
import { generationArtifactsChanged, mergeGenerationStatus, operationInFlight, operationLabel, roundNeedsPolling } from "./generationState";
import { layoutFits, manualLayout, moveLayout } from "./overlayLayout";

const operation: ImageSetImageOperation = { id: "op", row_version: 1, state: "queued", kind: "image", phase: "model_image",
  wait_closed: false, error: null, is_mock: true, model: "mock", request_id: null, cost_state: null, cost_actual: null, usage: null };
const round: ImageSetGeneration = { id: "round", image_set_id: "root", plan_version_id: "plan", language: "zh", created_at: "2026-12-02",
  state: "active", row_version: 1, status_version: 1, cancel_requested: false, kind: "whole", source_composite_id: null,
  items: [{ id: "position", item_id: "item", current_composite: null, selection_version: 0,
    kind: "selling", number: 1, width: 800, height: 800, purpose: "用途", copy: "", prompt: "原图", layout: manualLayout(800, 800),
    operation, composite: null }] };

describe("image-set generation state", () => {
  it("preserves received-response failure details through status polling and stops polling a finished round", () => {
    // provider_response_processing_failed is the backend outcome reason, not an operation state.
    const failed: ImageSetImageOperation = { ...operation, row_version: 2, state: "failed", is_mock: false,
      error: "供应商已返回响应，但图片解析、下载或校验失败，可能已计费；不会自动重试。请凭请求编号核对结果。",
      request_id: "provider-receipt", cost_state: "unconfirmed" };
    const status: ImageSetGenerationStatus = { ...round, state: "finished", status_version: 2, items: [{
      id: "position", operation: failed, latest_composite_id: null, current_composite_id: null,
      selection_version: 0, latest_feedback_version: 0, current_feedback_version: 0,
    }] };
    const merged = mergeGenerationStatus(round, status);
    expect(merged?.items[0].operation).toEqual(failed);
    expect(operationLabel(failed)).toBe("sets.generation.failed");
    expect(operationInFlight(failed)).toBe(false);
    expect(roundNeedsPolling(merged)).toBe(false);
    expect(generationArtifactsChanged(round, status)).toBe(true);
    expect(roundNeedsPolling({ ...status, state: "active" })).toBe(true);
  });
  it("keeps unconfirmed positions visible and binds slot receipts to the exact target", () => {
    const pending: ImageSetGeneration = { ...round, confirmation_mode: "per_slot",
      items: [{ ...round.items[0], row_version: 1, operation: null }] };
    expect(operationInFlight(null)).toBe(false);
    expect(roundNeedsPolling(pending)).toBe(true);
    expect(isImageSetWriteResponse(pending, "image_sets:root:slots:round:position:save")).toBe(true);
    expect(isImageSetWriteResponse(pending, "image_sets:root:slots:round:position:confirm")).toBe(false);
    expect(isImageSetWriteResponse(pending, "image_sets:root:slots:other:position:save")).toBe(false);
    expect(isImageSetWriteResponse(pending, "image_sets:root:slots:round:other:save")).toBe(false);
    expect(isImageSetWriteResponse({ ...pending, confirmation_mode: "all" }, "image_sets:root:generations")).toBe(false);
    const status: ImageSetGenerationStatus = { ...pending, status_version: 2, items: [{ id: "position", row_version: 2,
      operation: null, latest_composite_id: null, current_composite_id: null, selection_version: 0,
      latest_feedback_version: 0, current_feedback_version: 0 }] };
    expect(generationArtifactsChanged(pending, status)).toBe(true);
    expect(mergeGenerationStatus(pending, status)?.items[0].row_version).toBe(1);
  });
  it("merges progress without replacing accepted inputs or a newer revision", () => {
    const status: ImageSetGenerationStatus = { ...round, status_version: 2, items: [{ id: "position",
      operation: { ...operation, row_version: 2, state: "running" }, latest_composite_id: null,
      current_composite_id: null, selection_version: 0, latest_feedback_version: 0, current_feedback_version: 0 }] };
    expect(mergeGenerationStatus(round, status)?.items[0]).toMatchObject({ copy: "", prompt: "原图", operation: { state: "running" } });
    expect(mergeGenerationStatus({ ...round, status_version: 3 }, status)?.status_version).toBe(3);
    expect(generationArtifactsChanged(round, status)).toBe(false);
    status.items[0].latest_feedback_version = 1;
    expect(generationArtifactsChanged(round, status)).toBe(true);
    status.items[0].latest_feedback_version = 0;
    status.items[0].latest_composite_id = "new-result";
    expect(generationArtifactsChanged(round, status)).toBe(true);
    expect(mergeGenerationStatus(round, { ...status, id: "another-round" })).toBe(round);
  });
  it("continues watching local revisions after the whole round finished, and stops after unknown wait is closed", () => {
    expect(roundNeedsPolling({ ...round, state: "finished" })).toBe(true);
    expect(operationInFlight({ ...operation, state: "unknown", wait_closed: false })).toBe(true);
    expect(operationInFlight({ ...operation, state: "unknown", wait_closed: true })).toBe(false);
  });
  it("retains an uncertain receipt when the response belongs to another root/round or lacks an image contract", () => {
    expect(isImageSetWriteResponse(round, "image_sets:root:generations")).toBe(true);
    expect(isImageSetWriteResponse(round, "image_sets:other:generations")).toBe(false);
    expect(isImageSetWriteResponse(round, "image_sets:root:generations:other:cancel")).toBe(false);
    expect(isImageSetWriteResponse({ ...round, items: [{ ...round.items[0], composite: {} }] }, "image_sets:root:generations")).toBe(false);
  });
  it("maps drag coordinates without cropping or changing type layout", () => {
    const layout = manualLayout(800, 1200);
    expect(moveLayout(layout, -50, 9000, 800, 1200)).toEqual({ ...layout, x: 0, y: 1200 - layout.box_height });
    expect(moveLayout(layout, 40.8, 55.1, 800, 1200)).toMatchObject({ x: 41, y: 55 });
    expect(layoutFits({ ...layout, x: 800 }, 800, 1200)).toBe(false);
    expect(layoutFits(layout, 800, 1200)).toBe(true);
  });
});
