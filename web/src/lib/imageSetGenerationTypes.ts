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
  copy: string; layout: ImageSetOverlayLayout | null; language: ImageSetDraft["language"]; width: number; height: number;
  render_mode?: "local_overlay" | "native";
  byte_size: number; sha256: string; is_late: boolean; preview_url: string; download_url: string;
  feedback: ImageSetFeedback; feedback_version: number; feedback_actor: string | null; feedback_updated_at: string | null;
  prompt: string; base_artifact_id: string | null; parent_composite_id?: string | null; context_id?: string | null;
}
export interface ImageSetGenerationSummary {
  id: string; image_set_id: string; plan_version_id: string | null; language: ImageSetDraft["language"]; created_at: string;
  workflow_mode?: "planned" | "reference_guided"; context_id?: string | null;
  state: "active" | "finished" | "cancelled"; row_version: number; status_version: number; cancel_requested: boolean;
  kind: "whole" | "single_revision"; source_composite_id: string | null;
  confirmation_mode?: "all" | "per_slot";
  has_uncertain_request?: boolean;
}
export interface ImageSetGenerationItem extends ImageSetPlanPosition {
  id: string; item_id: string; width: number; height: number; purpose: string; copy: string; prompt: string;
  row_version?: number;
  layout: ImageSetOverlayLayout | null; operation: ImageSetImageOperation | null; composite: ImageSetComposite | null;
  render_mode?: "local_overlay" | "native";
  current_composite: ImageSetComposite | null; selection_version: number;
}
export interface ImageSetGeneration extends ImageSetGenerationSummary { items: ImageSetGenerationItem[] }
export interface ImageSetGenerationStatus extends ImageSetGenerationSummary {
  items: { id: string; row_version?: number; operation: ImageSetImageOperation | null; latest_composite_id: string | null;
    current_composite_id: string | null; selection_version: number; latest_feedback_version: number; current_feedback_version: number }[];
}
export type ImageSetGenerationAction = "cancel" | "retry" | "close-wait" | "resume-local" | "end-local";
export interface ImageSetCompositionDraft {
  id: string; image_set_id: string; generation_id: string; generation_item_id: string; source_composite_id: string;
  row_version: number; copy: string; layout: ImageSetOverlayLayout; language: ImageSetDraft["language"];
  input_sha256: string | null; preflight: Record<string, unknown> | null; accepted_operation_id: string | null;
}
export interface ImageSetCompositionAccepted { operation_id: string; draft: ImageSetCompositionDraft }
export type ImageSetCompositionInput = Pick<ImageSetCompositionDraft, "copy" | "layout">;

export type ImageSetFeedback = "undecided" | "adopted" | "discarded";
export interface ImageSetSelection {
  image_set_id: string; generation_id: string; generation_item_id: string; composite_id: string | null;
  row_version: number; actor_label: string | null; updated_at: string | null;
}
export interface ImageSetFeedbackResponse { composite: ImageSetComposite; selection: ImageSetSelection }
export interface ImageSetFeedbackEvent {
  id: string; composite_id: string; revision: number; previous_feedback: ImageSetFeedback; feedback: ImageSetFeedback;
  actor_label: string; reason: string | null; created_at: string;
}
export interface ImageSetSelectionEvent {
  id: string; generation_item_id: string; revision: number; previous_composite_id: string | null; composite_id: string | null;
  actor_label: string; reason: string | null; created_at: string;
  version_no: number | null;
}
export interface ImageSetRevisionDraft {
  id: string; image_set_id: string; source_composite: ImageSetComposite; source_base_url: string; row_version: number;
  context_id?: string | null; item_id?: string | null; natural_language_feedback?: string; selected_prompt_version_id?: string | null;
  prompt: string; copy?: string | null; assets: { id: string; name: string; primary: boolean; preview_url: string; width: number; height: number }[];
  selected_asset_ids: string[]; input_max_count: number; model: string; is_mock: boolean; creates_new_round: boolean;
  has_uncertain_request: boolean;
  input_sha256: string | null; preflight: Record<string, unknown> | null; accepted_operation_id: string | null;
}
export type ImageSetRevisionInput = Pick<ImageSetRevisionDraft, "prompt" | "copy" | "selected_asset_ids" | "natural_language_feedback">;
export interface ImageSetRevisionAccepted { operation_id: string; generation_id: string; draft: ImageSetRevisionDraft }
