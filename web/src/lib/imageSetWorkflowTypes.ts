export interface ImageSetWorkflowScope {
  environment: string;
  set_id: string;
  context_id: string;
  item_id: string;
}
export interface ImageSetWorkflowContext {
  environment: string;
  id: string;
  set_id: string;
  input_sha256: string;
  created_at: string;
  accepted_root_version?: number;
  snapshot: {
    schema_version: 1;
    workflow_mode: "reference_guided";
    language: "zh" | "ms" | "id" | "fil";
    source_draft_revision: number;
    source_root_version: number;
    product_assets: Array<{ asset_id: string; sha256: string }>;
    product_info_text: string;
    user_supplementary_input: string;
    platform: "TikTok Shop" | "Shopee" | "Lazada";
    market: "ID" | "MY" | "PH";
    items: Array<{ item_id: string; kind: "selling" | "scene" | "white" | "detail";
      number: number; width: number; height: number }>;
  };
}
export interface ImageSetReferenceAsset {
  environment: string;
  id: string;
  set_id: string;
  filename: string;
  mime_type: "image/png";
  width: number;
  height: number;
  byte_size: number;
  sha256: string;
  original_sha256: string;
  content_url: string;
}
export interface ImageSetSlotDraft extends ImageSetWorkflowScope {
  id: string;
  row_version: number;
  reference_asset_id: string | null;
  copy: string;
  visual_prompt: string;
  input_sha256: string;
  selected_prompt_version_id: string | null;
  confirmed_prompt_version_id: string | null;
  plan_warnings?: string[];
}
export interface WorkflowPlanWrite {
  expected_draft_id: string;
  expected_row_version: number;
  expected_input_sha256: string;
  prompt_version_id: string;
  acknowledge_warnings: boolean;
}
export interface WorkflowPromptVersion extends ImageSetWorkflowScope {
  id: string; slot_draft_id: string; revision_draft_id: string | null;
  source: "manual" | "reference_analysis" | "prompt_rewrite";
  source_prompt_version_id: string | null; reference_asset_id: string | null;
  copy: string; visual_prompt: string; input_sha256: string;
  rules_version: string; rules_sha256: string; operation_id: string | null; attempt_id: string | null;
  document: { language: string; reference_observations?: string[]; product_anchors?: string[];
    change_items?: string[]; preserve_items?: string[]; conflicts?: string[]; unknowns?: string[]; copy: string; visual_prompt?: string; edit_prompt?: string };
  applicable: boolean; created_at: string;
}
export interface ImageSetSlotDraftPatch {
  expected_draft_id: string;
  expected_row_version: number;
  reference_asset_id?: string | null;
  copy?: string;
  visual_prompt?: string;
}
export interface ImageSetWorkflowCapabilities {
  reference_guided_enabled: boolean;
  reference_upload_max_bytes: number;
  reference_upload_max_pixels: number;
  reference_processed_max_bytes: number;
}
