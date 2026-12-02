import type { ImageSetDraft, ImageSetPlanPosition } from "./types";

export interface ImageSetOverlayLayout {
  x: number; y: number; box_width: number; box_height: number; font_size: number; line_spacing: number;
  align: "left" | "center" | "right"; text_color: string; background_color: string; negative_space: string;
}
export interface ImageSetImageOperation {
  id: string; row_version: number; state: string; kind: "image" | "local_composition"; phase: string;
  wait_closed: boolean; error: string | null; is_mock: boolean; model: string | null; request_id: string | null;
  cost_state: string | null; cost_actual: string | null; usage: Record<string, unknown> | null;
}
export interface ImageSetComposite {
  id: string; item_id: string; generation_id: string; generation_item_id: string; version_no: number; created_at: string;
  copy: string; layout: ImageSetOverlayLayout; language: ImageSetDraft["language"]; width: number; height: number;
  byte_size: number; sha256: string; is_late: boolean; preview_url: string; download_url: string; feedback: "undecided";
}
export interface ImageSetGenerationSummary {
  id: string; image_set_id: string; plan_version_id: string; language: ImageSetDraft["language"]; created_at: string;
  state: "active" | "finished" | "cancelled"; row_version: number; status_version: number; cancel_requested: boolean;
}
export interface ImageSetGenerationItem extends ImageSetPlanPosition {
  id: string; item_id: string; width: number; height: number; purpose: string; copy: string; prompt: string;
  layout: ImageSetOverlayLayout; operation: ImageSetImageOperation; composite: ImageSetComposite | null;
}
export interface ImageSetGeneration extends ImageSetGenerationSummary { items: ImageSetGenerationItem[] }
export interface ImageSetGenerationStatus extends ImageSetGenerationSummary {
  items: { id: string; operation: ImageSetImageOperation; latest_composite_id: string | null }[];
}
export type ImageSetGenerationAction = "cancel" | "retry" | "close-wait" | "resume-local" | "end-local";
export interface ImageSetCompositionDraft {
  id: string; image_set_id: string; generation_id: string; generation_item_id: string; source_composite_id: string;
  row_version: number; copy: string; layout: ImageSetOverlayLayout; language: ImageSetDraft["language"];
  input_sha256: string | null; preflight: Record<string, unknown> | null; accepted_operation_id: string | null;
}
export interface ImageSetCompositionAccepted { operation_id: string; draft: ImageSetCompositionDraft }
export type ImageSetCompositionInput = Pick<ImageSetCompositionDraft, "copy" | "layout">;
