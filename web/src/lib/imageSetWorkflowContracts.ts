import type { ImageSetReferenceAsset, ImageSetSlotDraft, ImageSetWorkflowCapabilities, ImageSetWorkflowContext, WorkflowPromptVersion } from "./imageSetWorkflowTypes";
import { workflowExecutionWriteResponse } from "./imageSetWorkflowExecutionContracts";

const object = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const uuid = (value: unknown) => typeof value === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value);
const hash = (value: unknown) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const positive = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0;
const optionalId = (value: unknown) => value === null || uuid(value);
const environmentMatches = (value: Record<string, unknown>, environment?: string) => hash(value.environment)
  && (environment === undefined || value.environment === environment);

export function isWorkflowCapabilities(value: unknown): value is ImageSetWorkflowCapabilities {
  return object(value) && typeof value.reference_guided_enabled === "boolean"
    && positive(value.reference_upload_max_bytes) && positive(value.reference_upload_max_pixels)
    && positive(value.reference_processed_max_bytes);
}

export function isWorkflowContext(value: unknown, root: string, environment?: string): value is ImageSetWorkflowContext {
  if (!object(value) || !environmentMatches(value, environment) || !uuid(value.id) || value.set_id !== root
    || !hash(value.input_sha256) || typeof value.created_at !== "string" || !Number.isFinite(Date.parse(value.created_at))
    || !object(value.snapshot) || (value.accepted_root_version !== undefined && !positive(value.accepted_root_version))) return false;
  const s = value.snapshot;
  if (s.schema_version !== 1 || s.workflow_mode !== "reference_guided" || !["zh", "ms", "id", "fil"].includes(String(s.language))
    || !["TikTok Shop", "Shopee", "Lazada"].includes(String(s.platform)) || !["ID", "MY", "PH"].includes(String(s.market))
    || !positive(s.source_root_version) || !positive(s.source_draft_revision) || typeof s.product_info_text !== "string"
    || typeof s.user_supplementary_input !== "string" || !Array.isArray(s.product_assets) || !s.product_assets.length
    || s.product_assets.length > 6 || !Array.isArray(s.items) || !s.items.length || s.items.length > 10) return false;
  const assets = s.product_assets;
  const items = s.items;
  return assets.every((v: unknown) => object(v) && uuid(v.asset_id) && hash(v.sha256))
    && new Set(assets.map((v) => v.asset_id)).size === assets.length
    && items.every((v: unknown) => object(v) && uuid(v.item_id) && ["selling", "scene", "white", "detail"].includes(String(v.kind))
      && positive(v.number) && v.number <= 10 && [v.width, v.height].every((n) => positive(n) && n >= 512 && n <= 8192 && n % 16 === 0))
    && new Set(items.map((v) => v.item_id)).size === items.length
    && new Set(items.map((v) => `${v.kind}:${v.number}`)).size === items.length;
}

export function isWorkflowReference(value: unknown, root: string, environment?: string): value is ImageSetReferenceAsset {
  return object(value) && environmentMatches(value, environment) && uuid(value.id) && value.set_id === root
    && typeof value.filename === "string" && value.filename.length > 0 && value.filename.length <= 255
    && value.mime_type === "image/png" && positive(value.width) && positive(value.height) && positive(value.byte_size)
    && hash(value.sha256) && hash(value.original_sha256)
    && value.content_url === `/api/image-sets/${root}/reference-assets/${value.id}/content`;
}

export function isWorkflowDraft(value: unknown, root: string, context: string, item: string, environment?: string): value is ImageSetSlotDraft {
  return object(value) && environmentMatches(value, environment) && uuid(value.id) && value.set_id === root
    && value.context_id === context && value.item_id === item && positive(value.row_version)
    && optionalId(value.reference_asset_id) && typeof value.copy === "string" && typeof value.visual_prompt === "string"
    && hash(value.input_sha256) && optionalId(value.selected_prompt_version_id) && optionalId(value.confirmed_prompt_version_id)
    && (value.plan_warnings === undefined || Array.isArray(value.plan_warnings) && value.plan_warnings.every((v) => typeof v === "string"))
    && (value.confirmed_prompt_version_id === null || value.confirmed_prompt_version_id === value.selected_prompt_version_id);
}

export function isWorkflowPrompt(v: unknown, root: string, context: string, item: string): v is WorkflowPromptVersion {
  if (!object(v) || !environmentMatches(v) || v.set_id !== root || v.context_id !== context || v.item_id !== item
    || !uuid(v.id) || !uuid(v.slot_draft_id) || !optionalId(v.revision_draft_id) || !optionalId(v.reference_asset_id)
    || !optionalId(v.source_prompt_version_id) || !optionalId(v.operation_id) || !optionalId(v.attempt_id)
    || !["manual", "reference_analysis", "prompt_rewrite"].includes(String(v.source))
    || typeof v.copy !== "string" || typeof v.visual_prompt !== "string" || !hash(v.input_sha256) || !hash(v.rules_sha256)
    || typeof v.rules_version !== "string" || typeof v.applicable !== "boolean" || typeof v.created_at !== "string"
    || !Number.isFinite(Date.parse(v.created_at)) || !object(v.document) || !["zh", "ms", "id", "fil"].includes(String(v.document.language))) return false;
  if (v.source === "manual" ? v.operation_id !== null || v.attempt_id !== null : !uuid(v.operation_id) || !uuid(v.attempt_id)) return false;
  return v.document.copy === v.copy && (v.document.visual_prompt ?? v.document.edit_prompt) === v.visual_prompt
    && ["reference_observations", "product_anchors", "conflicts", "unknowns"].every((key) => v.document && object(v.document)
      && (v.document[key] === undefined || Array.isArray(v.document[key]) && v.document[key].every((text) => typeof text === "string")))
    && (!v.applicable || v.source === "reference_analysis" && uuid(v.reference_asset_id));
}

export function workflowWriteResponse(value: unknown, route: string, environment?: string): boolean | null {
  const execution = workflowExecutionWriteResponse(value, route, environment);
  if (execution !== null) return execution;
  const parts = route.split(":");
  if (parts[0] !== "image_sets" || !uuid(parts[1])) return null;
  if (parts.length === 3 && parts[2] === "workflow-contexts") return isWorkflowContext(value, parts[1], environment);
  if (parts.length === 3 && parts[2] === "reference-assets") return isWorkflowReference(value, parts[1], environment);
  if (parts.length === 6 && parts[2] === "workflow" && ["save", "prompt-selection", "plan-confirmations"].includes(parts[5])) {
    return uuid(parts[3]) && uuid(parts[4]) && isWorkflowDraft(value, parts[1], parts[3], parts[4], environment);
  }
  return null;
}
