import type { ImageSetWorkflowContext, ImageSetWorkflowScope } from "./imageSetWorkflowTypes";
import type { WorkflowOperationSummary } from "./imageSetWorkflowExecutionTypes";
import { isWorkflowOperation } from "./imageSetWorkflowExecutionContracts";

export const reviewCategories = ["product_consistency", "structure", "anatomy_clothing", "text", "layout", "specification"] as const;
export type ReviewCategory = typeof reviewCategories[number];
export interface ReviewItem {
  category: ReviewCategory; status: "pass" | "passed" | "issue" | "unverifiable";
  location?: string; evidence: string; suggestion: string;
}
export interface ReviewFileFacts {
  sha256: string; width: number; height: number; format: "PNG" | "JPEG" | "WEBP"; byte_size: number;
  expected_width: number; expected_height: number; expected_format: "PNG" | "JPEG" | "WEBP" | null;
  dimensions_match: boolean; format_match: boolean | null;
}
export interface ResultReview extends ImageSetWorkflowScope {
  id: string; document: { schema_version?: 2; composite_id: string; items: ReviewItem[]; file_facts?: ReviewFileFacts };
  input_sha256: string; composite_sha256: string; rules_version: string; rules_sha256: string;
  operation_id: string; attempt_id: string; created_at: string; model: string; is_mock: boolean; historical: boolean;
}
export interface ResultReviewStatus extends ImageSetWorkflowScope {
  composite_id: string; status_revision: string; operation: WorkflowOperationSummary | null;
  admission: { can_submit: boolean; requires_acknowledgement: boolean };
  provider_error: string | null; model: string | null; reference_available: boolean;
  artifact_revision: number; latest_review_id: string | null;
}

const object = (v: unknown): v is Record<string, unknown> => Boolean(v && typeof v === "object" && !Array.isArray(v));
const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
const uuid = (v: unknown) => typeof v === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(v);
const positive = (v: unknown): v is number => typeof v === "number" && Number.isSafeInteger(v) && v > 0;
const scope = (v: Record<string, unknown>, context: ImageSetWorkflowContext, itemId: string) =>
  v.environment === context.environment && v.set_id === context.set_id && v.context_id === context.id && v.item_id === itemId;
const nullableText = (v: unknown) => v === null || typeof v === "string";

export function isResultReviewStatus(v: unknown, context: ImageSetWorkflowContext, itemId: string, compositeId: string): v is ResultReviewStatus {
  return object(v) && scope(v, context, itemId) && v.composite_id === compositeId && hash(v.status_revision)
    && (v.operation === null || isWorkflowOperation(v.operation) && v.operation.task === "result_review" && v.operation.composite_id === compositeId)
    && object(v.admission) && typeof v.admission.can_submit === "boolean" && typeof v.admission.requires_acknowledgement === "boolean"
    && nullableText(v.provider_error) && nullableText(v.model) && typeof v.reference_available === "boolean"
    && typeof v.artifact_revision === "number" && Number.isSafeInteger(v.artifact_revision) && v.artifact_revision >= 0
    && (v.latest_review_id === null || uuid(v.latest_review_id));
}

export function isResultReview(v: unknown, context: ImageSetWorkflowContext, itemId: string, compositeId: string, sha: string): v is ResultReview {
  if (!object(v) || !scope(v, context, itemId) || ![v.id, v.operation_id, v.attempt_id].every(uuid)
    || !hash(v.input_sha256) || !hash(v.rules_sha256) || v.composite_sha256 !== sha || typeof v.rules_version !== "string"
    || typeof v.created_at !== "string" || !Number.isFinite(Date.parse(v.created_at)) || typeof v.model !== "string"
    || typeof v.is_mock !== "boolean" || typeof v.historical !== "boolean" || !object(v.document)) return false;
  const doc = v.document;
  if (doc.composite_id !== compositeId || !Array.isArray(doc.items) || !doc.items.length || doc.items.length > 30
    || !doc.items.every((item: unknown) => object(item) && reviewCategories.includes(item.category as ReviewCategory)
      && ["pass", "passed", "issue", "unverifiable"].includes(String(item.status))
      && typeof item.evidence === "string" && typeof item.suggestion === "string")) return false;
  if (doc.schema_version === undefined) return doc.file_facts === undefined;
  const f = doc.file_facts;
  return doc.schema_version === 2 && doc.items.every((item) => typeof item.location === "string" && item.location.length > 0
    && item.evidence.length > 0 && item.status !== "passed")
    && new Set(doc.items.map((item) => item.category)).size === reviewCategories.length
    && object(f) && f.sha256 === sha && [f.width, f.height, f.byte_size, f.expected_width, f.expected_height].every(positive)
    && ["PNG", "JPEG", "WEBP"].includes(String(f.format)) && (f.expected_format === null || ["PNG", "JPEG", "WEBP"].includes(String(f.expected_format)))
    && f.dimensions_match === (f.width === f.expected_width && f.height === f.expected_height)
    && f.format_match === (f.expected_format === null ? null : f.format === f.expected_format);
}
