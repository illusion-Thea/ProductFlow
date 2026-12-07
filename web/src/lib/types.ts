import type { ImageSetOverlayLayout } from "./imageSetGenerationTypes";
export type * from "./imageSetGenerationTypes";

export type ProductWorkflowState = "draft" | "copy_ready" | "poster_ready" | "failed";
export type CopyStatus = "draft" | "confirmed";
export type PosterKind = "main_image" | "promo_poster";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "unknown";
export type SourceAssetKind = "original_image" | "reference_image" | "processed_product_image";
export type ImageSessionAssetKind = "reference_upload" | "generated_image";
export type WorkflowNodeType =
  | "product_context"
  | "reference_image"
  | "copy_generation"
  | "image_generation";
export type WorkflowNodeStatus = "idle" | "queued" | "running" | "succeeded" | "failed" | "cancelled" | "unknown";
export type WorkflowNodeRunStatusValue = WorkflowNodeStatus;
export type WorkflowRunStatus = "running" | "succeeded" | "failed" | "cancelled" | "unknown";
export type WorkflowRetryHint = "retry_later" | "revise_input" | "check_settings";
export type CanvasTemplateKind = "full_canvas" | "node_group";
export type CanvasTemplateScenario =
  | "main_image"
  | "taobao_main_image"
  | "xiaohongshu_image"
  | "multi_angle"
  | "sku_variant"
  | "feature_infographic"
  | "size_spec"
  | "scale_reference"
  | "package_checklist"
  | "usage_steps"
  | "comparison"
  | "model_lifestyle"
  | "scene_image"
  | "detail_material"
  | "campaign_promotion"
  | "short_video_cover"
  | "white_background";

export interface SessionState {
  authenticated: boolean;
  access_required: boolean;
}

export interface SourceAsset {
  id: string;
  kind: SourceAssetKind;
  original_filename: string;
  mime_type: string;
  source_poster_variant_id?: string | null;
  download_url: string;
  preview_url: string;
  thumbnail_url: string;
  created_at: string;
}

export interface CreativeBriefSummary {
  id: string;
  payload: {
    positioning?: string;
    audience?: string;
    selling_angles?: string[];
    taboo_phrases?: string[];
    poster_style_hint?: string;
    [key: string]: unknown;
  };
  provider_name: string;
  model_name: string;
  prompt_version: string;
  created_at: string;
}

export interface CopyBlock {
  id: string;
  role?: string | null;
  label?: string | null;
  text: string;
  note?: string | null;
  visual_hint?: string | null;
  priority?: number | null;
}

export interface CopySection {
  id: string;
  title?: string | null;
  body?: string | null;
  items: CopyBlock[];
  visual_hint?: string | null;
}

export type CopyContent =
  | { kind: "freeform"; text: string }
  | { kind: "blocks"; blocks: CopyBlock[] }
  | { kind: "layout_brief"; sections: CopySection[] };

export interface VisualGuidance {
  main_message?: string | null;
  hierarchy: string[];
  composition_hint?: string | null;
  text_density?: "none" | "low" | "medium" | "high" | null;
  avoid: string[];
}

export interface CopyPayloadV2 {
  version: 2;
  purpose?: string | null;
  summary: string;
  content: CopyContent;
  visual_guidance?: VisualGuidance | null;
}

export interface CopySet {
  id: string;
  creative_brief_id: string | null;
  status: CopyStatus;
  structured_payload: CopyPayloadV2;
  model_structured_payload: CopyPayloadV2 | null;
  provider_name: string;
  model_name: string;
  prompt_version: string;
  created_at: string;
  updated_at: string;
  edited_at: string | null;
  confirmed_at: string | null;
}

export interface PosterVariant {
  id: string;
  product_id: string;
  copy_set_id: string;
  kind: PosterKind;
  template_name: string;
  mime_type: string;
  width: number;
  height: number;
  download_url: string;
  preview_url: string;
  thumbnail_url: string;
  created_at: string;
}

export interface ProductSummary {
  id: string;
  name: string;
  category: string | null;
  price: string | null;
  workflow_state: ProductWorkflowState;
  latest_copy_status: CopyStatus | null;
  latest_poster_at: string | null;
  source_image_filename: string | null;
  source_image_download_url: string | null;
  source_image_preview_url: string | null;
  source_image_thumbnail_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProductListResponse {
  items: ProductSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface ProductDetail {
  id: string;
  name: string;
  category: string | null;
  price: string | null;
  source_note: string | null;
  workflow_state: ProductWorkflowState;
  source_assets: SourceAsset[];
  latest_brief: CreativeBriefSummary | null;
  current_confirmed_copy_set: CopySet | null;
  copy_sets: CopySet[];
  poster_variants: PosterVariant[];
  created_at: string;
  updated_at: string;
}

export interface ProductHistory {
  copy_sets: CopySet[];
  poster_variants: PosterVariant[];
}

export interface CreateProductInput {
  name: string;
  category?: string;
  price?: string;
  source_note?: string;
  canvas_template_key?: string;
  template_language?: string;
  file: File;
  referenceFiles?: File[];
}

export interface WorkflowNode {
  id: string;
  workflow_id: string;
  node_type: WorkflowNodeType;
  title: string;
  position_x: number;
  position_y: number;
  config_json: Record<string, unknown>;
  status: WorkflowNodeStatus;
  output_json: Record<string, unknown> | null;
  failure_reason: string | null;
  is_retryable: boolean;
  attempt_count: number;
  retry_count: number;
  non_retryable_reason: string | null;
  retry_hint: WorkflowRetryHint | null;
  last_run_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowEdge {
  id: string;
  workflow_id: string;
  source_node_id: string;
  target_node_id: string;
  source_handle: string | null;
  target_handle: string | null;
  created_at: string;
}

export interface WorkflowNodeRun {
  execution?: ExecutionSummary | null;
  id: string;
  workflow_run_id: string;
  node_id: string;
  status: WorkflowNodeRunStatusValue;
  output_json: Record<string, unknown> | null;
  failure_reason: string | null;
  copy_set_id: string | null;
  poster_variant_id: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface WorkflowNodeRunStatus {
  execution?: ExecutionSummary | null;
  id: string;
  workflow_run_id: string;
  node_id: string;
  status: WorkflowNodeRunStatusValue;
  failure_reason: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface WorkflowRun {
  row_version?: number;
  id: string;
  workflow_id: string;
  status: WorkflowRunStatus;
  started_at: string;
  finished_at: string | null;
  failure_reason: string | null;
  progress_metadata: Record<string, unknown> | null;
  is_retryable: boolean;
  is_cancelable: boolean;
  queue_active_count: number;
  queue_running_count: number;
  queue_queued_count: number;
  queue_max_concurrent_tasks: number;
  queued_ahead_count: number | null;
  queue_position: number | null;
  node_runs: WorkflowNodeRun[];
}

export interface WorkflowRunStatusSummary {
  row_version?: number;
  id: string;
  workflow_id: string;
  status: WorkflowRunStatus;
  started_at: string;
  finished_at: string | null;
  failure_reason: string | null;
  progress_metadata: Record<string, unknown> | null;
  is_retryable: boolean;
  is_cancelable: boolean;
  queue_active_count: number;
  queue_running_count: number;
  queue_queued_count: number;
  queue_max_concurrent_tasks: number;
  queued_ahead_count: number | null;
  queue_position: number | null;
  node_runs: WorkflowNodeRunStatus[];
}

export interface WorkflowNodeStatusSummary {
  id: string;
  workflow_id: string;
  status: WorkflowNodeStatus;
  failure_reason: string | null;
  is_retryable: boolean;
  attempt_count: number;
  retry_count: number;
  non_retryable_reason: string | null;
  retry_hint: WorkflowRetryHint | null;
  last_run_at: string | null;
  updated_at: string;
}

export interface ProductWorkflow {
  id: string;
  product_id: string;
  title: string;
  active: boolean;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  runs: WorkflowRun[];
  created_at: string;
  updated_at: string;
}

export interface ProductWorkflowStatus {
  id: string;
  product_id: string;
  title: string;
  active: boolean;
  has_active_workflow: boolean;
  nodes: WorkflowNodeStatusSummary[];
  runs: WorkflowRunStatusSummary[];
  created_at: string;
  updated_at: string;
}

export interface CanvasTemplateScenarioMetadata {
  scenario: CanvasTemplateScenario;
  title: string;
  description: string;
  ecommerce_stage: string;
  tags: string[];
}

export interface CanvasTemplateOutputSlot {
  node_key: string;
  label: string;
  description: string;
}

export interface CanvasTemplateReferenceInputHint {
  node_key: string;
  role: string;
  label: string;
  required: boolean;
  description: string;
}

export interface CanvasTemplateSuggestedConnection {
  source_node_key: string;
  target_node_key: string;
  reason: string;
}

export interface CanvasTemplateDefaultExternalConnection {
  source: "existing_product_context";
  target_node_key: string;
  label: string;
}

export interface CanvasTemplatePreviewNode {
  key: string;
  node_type: WorkflowNodeType;
  title: string;
  position_x: number;
  position_y: number;
  size: string | null;
}

export interface CanvasTemplatePreviewEdge {
  source_node_key: string;
  target_node_key: string;
}

export interface CanvasTemplateSummary {
  key: string;
  version: number;
  kind: CanvasTemplateKind;
  title: string;
  description: string;
  source: "builtin" | "user";
  user_template_id: string | null;
  scenario: CanvasTemplateScenarioMetadata;
  preview_nodes: CanvasTemplatePreviewNode[];
  preview_edges: CanvasTemplatePreviewEdge[];
  output_slots: CanvasTemplateOutputSlot[];
  reference_input_hints: CanvasTemplateReferenceInputHint[];
  suggested_connections: CanvasTemplateSuggestedConnection[];
  default_external_connections: CanvasTemplateDefaultExternalConnection[];
}

export interface CanvasTemplateListResponse {
  items: CanvasTemplateSummary[];
}

export interface ApplyWorkflowTemplateGroupInput {
  template_key: string;
  position_x: number;
  position_y: number;
  template_language?: string;
}

export interface CreateUserTemplateGroupInput {
  title: string;
  description?: string;
  node_ids: string[];
}

export interface UpdateUserTemplateGroupInput {
  title?: string;
  description?: string;
}

export interface CopySetUpdateRequest {
  structured_payload: CopyPayloadV2;
}

export interface ImageSessionAsset {
  id: string;
  kind: ImageSessionAssetKind;
  original_filename: string;
  mime_type: string;
  download_url: string;
  preview_url: string;
  thumbnail_url: string;
  created_at: string;
}

export interface ImageSessionRound {
  id: string;
  prompt: string;
  assistant_message: string;
  size: string;
  model_name: string;
  provider_name: string;
  prompt_version: string;
  provider_response_id: string | null;
  previous_response_id: string | null;
  image_generation_call_id: string | null;
  generation_group_id: string | null;
  candidate_index: number;
  candidate_count: number;
  base_asset_id: string | null;
  selected_reference_asset_ids: string[];
  actual_size: string | null;
  provider_notes: string[];
  generated_asset: ImageSessionAsset;
  created_at: string;
}

export interface ImageToolOptions {
  model?: string | null;
  quality?: "auto" | "low" | "medium" | "high" | null;
  output_format?: "png" | "jpeg" | "webp" | null;
  output_compression?: number | null;
  background?: "auto" | "opaque" | "transparent" | null;
  moderation?: "auto" | "low" | null;
  action?: "auto" | "generate" | "edit" | null;
  input_fidelity?: "low" | "high" | null;
  partial_images?: number | null;
  n?: number | null;
}

export type ImageToolOptionKey = keyof ImageToolOptions;

export interface ImageSessionGenerationTask {
  retry_of_task_id?: string | null;
  row_version?: number;
  execution?: ExecutionSummary | null;
  id: string;
  session_id: string;
  status: JobStatus;
  prompt: string;
  size: string;
  base_asset_id: string | null;
  selected_reference_asset_ids: string[];
  generation_count: number;
  completed_candidates: number;
  active_candidate_index: number | null;
  progress_phase: string | null;
  progress_updated_at: string | null;
  provider_response_id: string | null;
  provider_response_status: string | null;
  progress_metadata: Record<string, unknown> | null;
  failure_reason: string | null;
  result_generation_group_id: string | null;
  tool_options: ImageToolOptions | null;
  provider_notes: string[];
  attempts: number;
  is_retryable: boolean;
  is_cancelable: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  queue_active_count: number;
  queue_running_count: number;
  queue_queued_count: number;
  queue_max_concurrent_tasks: number;
  queued_ahead_count: number | null;
  queue_position: number | null;
}

export interface ImageSessionSummary {
  id: string;
  title: string;
  rounds_count: number;
  latest_generated_asset: ImageSessionAsset | null;
  created_at: string;
  updated_at: string;
}

export interface ImageSessionDetail {
  id: string;
  title: string;
  assets: ImageSessionAsset[];
  rounds: ImageSessionRound[];
  generation_tasks: ImageSessionGenerationTask[];
  created_at: string;
  updated_at: string;
}

export interface ImageSessionStatus {
  id: string;
  title: string;
  rounds_count: number;
  latest_round_id: string | null;
  latest_generation_group_id: string | null;
  has_active_generation_task: boolean;
  generation_tasks: ImageSessionGenerationTask[];
  created_at: string;
  updated_at: string;
}

export interface ImageSessionListResponse {
  items: ImageSessionSummary[];
}

export interface ProductWritebackResponse {
  product_id: string;
  message: string;
}

export interface GalleryEntry {
  id: string;
  sku: string | null;
  row_version: number;
  image_session_asset_id: string;
  image_session_round_id: string | null;
  image_session_id: string;
  image_session_title: string;
  image: ImageSessionAsset;
  prompt: string | null;
  size: string | null;
  actual_size: string | null;
  model_name: string | null;
  provider_name: string | null;
  prompt_version: string | null;
  provider_response_id: string | null;
  image_generation_call_id: string | null;
  generation_group_id: string | null;
  candidate_index: number | null;
  candidate_count: number | null;
  base_asset_id: string | null;
  selected_reference_asset_ids: string[];
  provider_notes: string[];
  created_at: string;
}

export interface GalleryDateRange {
  start_date: string;
  end_date: string;
}

export type GalleryFilters = Partial<GalleryDateRange> & { sku_query?: string };
export interface GallerySkuOption { sku: string; count: number }
export interface UpdateGallerySkuInput {
  items: { id: string; row_version: number }[];
  sku: string | null;
}

export interface GalleryEntryListResponse {
  items: GalleryEntry[];
}

export type ConfigSource = "database" | "env_default";
export type ConfigInputType = "text" | "password" | "number" | "boolean" | "select" | "multi_select" | "textarea";

export interface ConfigOption {
  value: string;
  label: string;
}

export interface ConfigItem {
  key: string;
  label: string;
  category: string;
  input_type: ConfigInputType;
  description: string;
  value: string | number | boolean | string[] | null;
  source: ConfigSource;
  secret: boolean;
  has_value: boolean;
  options: ConfigOption[];
  minimum: number | null;
  maximum: number | null;
  updated_at: string | null;
}

export interface ConfigResponse {
  items: ConfigItem[];
}

export interface RuntimeConfig {
  image_set_max_assets: number;
  image_set_upload_max_pixels: number;
  image_set_info_max_length: number;
  upload_max_pixels: number;
  image_session_prompt_max_length: number;
  image_generation_max_dimension: number;
  image_tool_allowed_fields: ImageToolOptionKey[];
  admin_access_required: boolean;
  deletion_enabled: boolean;
}

export type ImageSetInfoField = "name" | "audience" | "sellingPoints" | "profile" | "craft" | "experience" | "styling";
export interface ImageSetDraft {
  platform: "TikTok Shop" | "Shopee" | "Lazada";
  market?: "ID" | "MY" | "PH";
  language: "zh" | "ms" | "id" | "fil";
  product_info_text: string;
  user_supplementary_input: string;
  /** Legacy receipts/session backups only; never used to render the editor. */
  info?: Record<string, string>;
  groups: Record<"main" | "detail", boolean>;
  types: Record<"selling" | "scene" | "white" | "detail", { enabled: boolean; count: number }>;
  sizes: Record<"main" | "detail", { width: number; height: number; ratio: "1:1" | "2:3" | "3:4" | "3:2" | "custom"; locked: boolean }>;
}
export interface ImageSetAsset {
  id: string; filename: string; mime_type: string; byte_size: number;
  processed_byte_size: number | null; original_width: number | null; original_height: number | null; resized: boolean | null;
  width: number; height: number; position: number; preview_url: string;
}
export interface ImageSetAnalysis {
  id: string; operation_id: string; input_revision: number; schema_version: number; created_at: string;
  product_info_text: string; user_supplementary_input: string;
  result: Record<string, string | { text: string; unknowns: string[]; sources: {
    kind: "user_input" | "visible_image" | "ai_suggestion" | "unknown"; asset_ids: string[]; explanation: string;
  }[] }>;
}
export interface ImageSetSummary {
  id: string; title: string | null; product_name: string; row_version: number; draft_revision: number;
  active_analysis_operation_id: string | null; latest_analysis_id: string | null; created_at: string; updated_at: string;
  active_planning_operation_id: string | null;
}
export interface ImageSetDetail extends ImageSetSummary {
  draft: ImageSetDraft; assets: ImageSetAsset[]; latest_analysis: ImageSetAnalysis | null;
}
export interface ImageSetStatus {
  id: string; row_version: number; draft_revision: number;
  active_analysis_operation_id: string | null; latest_analysis_id: string | null; has_uncertain_request: boolean;
  active_planning_operation_id: string | null;
  operation: {
    text_task: "analysis" | "planning";
    id: string; state: "queued" | "running" | "dispatch_blocked" | "awaiting_local_decision" | "succeeded" | "failed" | "unknown" | "cancelled";
    row_version: number; cancel_requested: boolean; error: string | null; wait_closed: boolean;
    model: string; is_mock: boolean; request_id: string | null; request_outcome: string | null;
    cost_state: string | null; cost_actual: string | null; usage: Record<string, unknown> | null;
  } | null;
}
export type ImageSetAction = "cancel" | "retry" | "close-wait" | "resume-local" | "end-local";
export interface ImageSetAccepted { operation_id: string; status: ImageSetStatus }
export type ImageSetPlanFieldName = "purpose" | "copy" | "prompt";
export type ImageSetPlanKind = keyof ImageSetDraft["types"];
export interface ImageSetPlanPosition { kind: ImageSetPlanKind; number: number }
export interface ImageSetPlanSource {
  kind: "user_input" | "visible_image" | "ai_suggestion" | "unknown";
  asset_ids: string[]; explanation: string; info_fields: (ImageSetInfoField | "product_info_text" | "user_supplementary_input")[];
  plan_fields: (ImageSetPlanPosition & { field: ImageSetPlanFieldName })[];
}
export interface ImageSetPlanSection { text: string; sources: ImageSetPlanSource[]; unknowns: string[] }
export interface ImageSetPlanField extends ImageSetPlanSection { user_locked: boolean; origin: "empty" | "manual" | "ai" }
export type ImageSetPlanEntry = ImageSetPlanPosition & Record<ImageSetPlanFieldName, ImageSetPlanField> & {
  layout?: ImageSetOverlayLayout | null; layout_origin?: "empty" | "manual" | "ai";
};
export interface ImageSetPlanDocument {
  language: ImageSetDraft["language"]; items: ImageSetPlanEntry[];
  render_mode?: "local_overlay" | "native"; style_brief?: string;
  native_prompt_version?: 1 | 2;
}
export type ImageSetPlanEdit = ImageSetPlanPosition & Record<ImageSetPlanFieldName, string> & {
  release_fields: ImageSetPlanFieldName[]; layout?: ImageSetOverlayLayout | null;
};
export interface ImageSetPlanVersion {
  id: string; language: ImageSetDraft["language"]; parent_version_id: string | null; source: "manual" | "ai";
  operation_id: string | null; input_revision: number; input_hash: string; schema_version: number; created_at: string;
  document: ImageSetPlanDocument;
  suggestions: { language: ImageSetDraft["language"]; style_brief?: string; items: (ImageSetPlanPosition & { width: number; height: number }
    & Record<ImageSetPlanFieldName, ImageSetPlanSection>)[] } | null;
}
export interface ImageSetPlanResponse {
  image_set_id: string; language: ImageSetDraft["language"]; row_version: number; current_input_hash: string;
  stale: boolean; version: ImageSetPlanVersion | null;
}

export interface GenerationQueueOverview {
  active_count: number;
  running_count: number;
  queued_count: number;
  max_concurrent_tasks: number;
}

export interface ConfigUpdateRequest {
  values?: Record<string, string | number | boolean | string[] | null>;
  reset_keys?: string[];
}

export interface SettingsLockState {
  unlocked: boolean;
  configured: boolean;
}

export type ProviderCapability = "text_responses" | "image_responses" | "image_images" | "image_google_gemini";
export type ProviderPurpose = "text" | "image";
export type ProviderType = "openai_compatible" | "google_gemini";

export interface ProviderProfile {
  id: string;
  name: string;
  provider_type: ProviderType;
  base_url: string | null;
  capabilities: ProviderCapability[];
  default_models: Record<string, unknown>;
  config: Record<string, unknown>;
  enabled: boolean;
  archived_at: string | null;
  has_api_key: boolean;
  created_at: string;
  updated_at: string;
}

export interface ProviderProfileCreateRequest {
  name: string;
  provider_type?: ProviderType;
  base_url?: string | null;
  api_key?: string | null;
  capabilities: ProviderCapability[];
  default_models?: Record<string, unknown>;
  config?: Record<string, unknown>;
  enabled?: boolean;
}

export interface ProviderProfileUpdateRequest {
  name?: string | null;
  provider_type?: ProviderType | null;
  base_url?: string | null;
  api_key?: string | null;
  capabilities?: ProviderCapability[] | null;
  default_models?: Record<string, unknown> | null;
  config?: Record<string, unknown> | null;
  enabled?: boolean | null;
}

export interface ProviderBinding {
  id: string;
  purpose: ProviderPurpose;
  provider_kind: string;
  provider_profile_id: string | null;
  model_settings: Record<string, unknown>;
  config: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface ProviderBindingUpdateRequest {
  provider_kind: string;
  provider_profile_id?: string | null;
  model_settings?: Record<string, unknown>;
  config?: Record<string, unknown>;
}

export interface ProviderConfigResponse {
  profiles: ProviderProfile[];
  bindings: ProviderBinding[];
}

export interface SettingsExportMetadata {
  schema_version: number;
  exported_at: string;
  app: string;
  compatibility: string;
  app_version: string;
}

export interface SettingsExportProviderProfile {
  id: string;
  name: string;
  provider_type: ProviderType;
  base_url: string | null;
  api_key: string | null;
  capabilities: ProviderCapability[];
  default_models: Record<string, unknown>;
  config: Record<string, unknown>;
  enabled: boolean;
}

export interface SettingsExportProviderBinding {
  purpose: ProviderPurpose;
  provider_kind: string;
  provider_profile_name?: string | null;
  provider_profile_id?: string | null;
  model_settings: Record<string, unknown>;
  config: Record<string, unknown>;
}

export interface SettingsExportPayload {
  metadata: SettingsExportMetadata;
  runtime_config: Record<string, string | number | boolean | string[] | null>;
  provider_profiles: SettingsExportProviderProfile[];
  provider_bindings: SettingsExportProviderBinding[];
}

export interface SettingsImportPreviewResponse {
  schema_version: number;
  runtime_config_count: number;
  provider_profile_count: number;
  provider_binding_count: number;
  provider_profile_names: string[];
  provider_binding_purposes: ProviderPurpose[];
  includes_api_keys: boolean;
  provider_profiles_with_api_key_count: number;
}

export interface SettingsImportCommitResponse {
  preview: SettingsImportPreviewResponse;
  config: ConfigResponse;
  provider_config: ProviderConfigResponse;
}

export interface DuplicateWorkflowNodeGroupInput {
  node_ids: string[];
  offset_x?: number;
  offset_y?: number;
  position_x?: number;
  position_y?: number;
}

export type ContentLanguage = "zh-CN" | "ms-MY" | "id-ID" | "fil-PH";
export type ExecutionState = "queued" | "running" | "dispatch_blocked" | "awaiting_local_decision" | "succeeded" | "failed" | "unknown" | "cancelled";
export type ExecutionAction = "retry" | "close-wait" | "resume-local" | "end-local";
export interface ExecutionSummary {
  previous_attempt_id?: string | null;
  kind?: string; purpose?: string; item_id?: string | null;
  operation_id: string; attempt_id: string; row_version: number; root_row_version: number;
  source_kind: "prototype" | "image_session" | "workflow"; source_id: string;
  state: ExecutionState; wait_closed_at: string | null; status_url: string; action_url: string; retry_url: string;
  current_recovery: { id: string; state: string; deadline_at: string; recovery_sequence: number; last_error: string | null } | null;
}
export interface PrototypeExperiment {
  id: string; mode: "synthetic"; status: string; source_asset_ids: string[];
  image_limit: number; image_reserved_count: number; quota_remaining: number;
}
export interface PrototypeDraft {
  composition_template_id?: string | null;
  sku: string | null; content_language: ContentLanguage; source_asset_ids: string[];
  output_spec: { width: number; height: number; test_only: true };
}
export interface PrototypePlan {
  id: string; revision: number; status: "draft" | "validated" | "accepted";
  content_language: ContentLanguage; preview_revision: number; source_draft_revision: number; input_sha256: string;
  slots: { item_id: string; slot_index: number; copy_payload: CopyPayloadV2; base_prompt: string; fact_refs: string[]; reference_refs: string[] }[];
}
export interface PrototypeStatus {
  operations_partial?: boolean;
  id: string; task_id: string; product_id: string; batch_id: string; experiment_run_id: string;
  business_state: "draft" | "awaiting_generation_confirmation" | "generating" | "awaiting_output_confirmation" | "revising" | "needs_attention" | "cancelling" | "cancelled";
  issue_code: string | null; row_version: number; status_version: number; current_plan_id: string | null;
  draft_content_language: ContentLanguage; draft_revision: number; image_limit: number; image_reserved_count: number; quota_remaining: number;
  slots: { id: string; slot_index: number; first_attempt_id: string | null }[]; operations: ExecutionSummary[];
}
export interface ExecutionArtifact {
  item_id?: string | null; sha256?: string; width?: number; height?: number;
  id: string; attempt_id: string; is_late: boolean; asset_kind: string; availability: string; content_url: string;
}
export interface PrototypeTask extends PrototypeStatus {
  draft: { sku: string | null; output_spec: PrototypeDraft["output_spec"]; evidence: { source_asset_id: string }[]; composition_config?: { template: { id: string } } };
  plans: PrototypePlan[]; artifacts: ExecutionArtifact[];
  composites?: CompositeVersion[]; composition_drafts?: CompositionDraft[];
  masks?: MaskAsset[];
}

export interface MaskRect { x: number; y: number; width: number; height: number }
export interface MaskInput {
  base_artifact_id: string; parent_composite_id: string; prompt: string;
  preview_width: number; preview_height: number; rect: MaskRect;
}
export interface MaskAsset {
  id: string; item_id: string; base_artifact_id: string; parent_composite_id: string;
  input_sha256: string; base_url: string; alpha_url: string; prompt: string;
  report: { actual_size: [number, number]; orientation: number; edited_pixels: number; protected_pixels: number };
}

export interface CompositionParameters {
  font_size: number; padding: number; text_height: number; line_spacing: number; block_spacing: number;
  text_color: string; background_color: string; align: "left" | "center" | "right";
}
export interface CompositionTemplate {
  id: string; key: string; version: number; font_version_id: string; defaults: CompositionParameters;
  parameter_schema: Record<string, unknown>;
}
export interface CompositionDiagnostic { code: string; field: string; context: Record<string, unknown> | null }
export interface CompositionDraftInput {
  base_artifact_id: string; parent_composite_id: string | null; copy_payload: CopyPayloadV2;
  content_language: ContentLanguage; template_version_id: string; parameters: CompositionParameters;
}
export interface CompositionDraft extends CompositionDraftInput {
  id: string; task_id: string; item_id: string; row_version: number; accepted_operation_id: string | null;
  preflight: { ready: boolean; input_sha256: string; diagnostics: CompositionDiagnostic[] } | null;
}
export interface CompositeVersion extends CompositionDraftInput {
  id: string; task_id: string; item_id: string; version_no: number; artifact_id: string;
  text_layer_version_id: string; layout_version_id: string; attempt_id: string; origin_base_attempt_id: string;
  source_plan_id: string; is_original_composite: boolean; input_sha256: string; sha256: string;
  width: number; height: number; byte_size: number; is_late: boolean; availability: string;
  printable_blocks: { id: string; text: string }[]; layout_report: Record<string, unknown>;
  content_url: string; download_url: string;
}

export type ExecutionRequestOutcome<T = unknown> =
  | { status: "not_found" }
  | { status: "closed" }
  | { status: "committed"; response: T; response_status: number; resource_id: string | null };
export type SubmissionResolution = Exclude<ExecutionRequestOutcome, { status: "not_found" }>;
