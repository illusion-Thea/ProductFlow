import { isGeneration } from "./imageSetGenerationContracts";
import type { ImageSetGeneration } from "./imageSetGenerationTypes";
import type { ImageSetSlotDraft } from "./imageSetWorkflowTypes";

export interface ReferenceGenerationInput {
  expected_draft_id: string; expected_row_version: number; expected_input_sha256: string;
  prompt_version_id: string; selected_asset_ids: string[];
}
export interface ReferenceGenerationConfirm extends ReferenceGenerationInput {
  preflight_sha256: string; acknowledge_possible_duplicate_charge: boolean;
}
export interface ReferenceGenerationPreflight {
  environment: string; set_id: string; context_id: string; item_id: string;
  draft_id: string; draft_row_version: number; prompt_version_id: string; input_sha256: string;
  compiled_prompt: string; copy: string; language: "zh" | "ms" | "id" | "fil"; compiler_version: "reference_rebuild_v1";
  width: number; height: number; model: string; is_mock: boolean; image_count: number; image_total_bytes: number;
  has_uncertain_request: boolean;
  images: { asset_id: string; sha256: string; width: number; height: number; byte_size: number; primary: boolean }[];
}
export interface ReferenceGenerationReceipt {
  environment: string; set_id: string; context_id: string; item_id: string; draft_id: string;
  accepted_draft_version: number; prompt_version_id: string; input_sha256: string;
  operation_id: string; generation_item_id: string; generation: ImageSetGeneration;
}
const object = (v: unknown): v is Record<string, unknown> => Boolean(v && typeof v === "object" && !Array.isArray(v));
const uuid = (v: unknown): v is string => typeof v === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(v);
const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
const positive = (v: unknown): v is number => typeof v === "number" && Number.isSafeInteger(v) && v > 0;

function source(v: unknown, root: string, context: string, item: string, environment?: string): v is Record<string, unknown> {
  return object(v) && v.set_id === root && v.context_id === context && v.item_id === item
    && hash(v.environment) && (environment === undefined || v.environment === environment)
    && uuid(v.draft_id) && uuid(v.prompt_version_id) && hash(v.input_sha256);
}
export function isReferenceGenerationPreflight(v: unknown, root: string, context: string, item: string, environment: string): v is ReferenceGenerationPreflight {
  return source(v, root, context, item, environment) && positive(v.draft_row_version)
    && typeof v.compiled_prompt === "string" && typeof v.copy === "string" && ["zh", "ms", "id", "fil"].includes(String(v.language))
    && v.compiler_version === "reference_rebuild_v1" && positive(v.width) && positive(v.height) && typeof v.model === "string"
    && typeof v.is_mock === "boolean" && typeof v.has_uncertain_request === "boolean"
    && positive(v.image_count) && positive(v.image_total_bytes)
    && Array.isArray(v.images) && v.images.length === v.image_count && v.images.length <= 6
    && v.images.every((a, i) => object(a) && uuid(a.asset_id) && hash(a.sha256) && positive(a.width) && positive(a.height)
      && positive(a.byte_size) && a.primary === (i === 0))
    && new Set(v.images.map((a) => a.asset_id)).size === v.images.length
    && v.images.reduce((sum, a) => sum + a.byte_size, 0) === v.image_total_bytes;
}
export function isReferenceGenerationReceipt(v: unknown, root: string, context: string, item: string, environment?: string): v is ReferenceGenerationReceipt {
  return source(v, root, context, item, environment) && positive(v.accepted_draft_version)
    && uuid(v.operation_id) && uuid(v.generation_item_id) && isGeneration(v.generation)
    && v.generation.image_set_id === root && v.generation.context_id === context && v.generation.workflow_mode === "reference_guided"
    && v.generation.items.some((p) => p.id === v.generation_item_id && p.item_id === item && p.operation?.id === v.operation_id);
}
export function referenceGenerationInput(draft: ImageSetSlotDraft, selected: string[]): ReferenceGenerationInput {
  if (!draft.confirmed_prompt_version_id) throw new Error("请先确认本图方案。");
  return { expected_draft_id: draft.id, expected_row_version: draft.row_version, expected_input_sha256: draft.input_sha256,
    prompt_version_id: draft.confirmed_prompt_version_id, selected_asset_ids: selected };
}
