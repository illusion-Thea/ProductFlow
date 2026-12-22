import type { WorkflowOperationReceipt, WorkflowOperationSummary, WorkflowStatus } from "./imageSetWorkflowExecutionTypes";

const object = (v: unknown): v is Record<string, unknown> => Boolean(v && typeof v === "object" && !Array.isArray(v));
const uuid = (v: unknown): v is string => typeof v === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(v);
const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
const positive = (v: unknown): v is number => typeof v === "number" && Number.isSafeInteger(v) && v > 0;
const idOrNull = (v: unknown) => v === null || uuid(v);
const textOrNull = (v: unknown) => v === null || typeof v === "string";
const actions = ["cancel", "retry", "close-wait", "resume-local", "end-local"];
const tasks = ["reference_analysis", "prompt_rewrite", "result_review"];

export function isWorkflowOperation(v: unknown): v is WorkflowOperationSummary {
  if (!object(v) || !uuid(v.id) || !positive(v.row_version) || typeof v.phase !== "string"
    || !["text", "image", "local_composition"].includes(String(v.kind))
    || !["queued", "running", "dispatch_blocked", "awaiting_local_decision", "succeeded", "failed", "unknown", "cancelled"].includes(String(v.state))
    || !["slot_draft_id", "revision_draft_id", "composite_id", "generation_id", "parent_operation_id"].every((k) => idOrNull(v[k]))
    || typeof v.wait_closed !== "boolean" || typeof v.cancel_requested !== "boolean"
    || !["error", "request_id", "request_outcome", "cost_state"].every((k) => textOrNull(v[k]))
    || !(v.is_mock === null || typeof v.is_mock === "boolean") || !Array.isArray(v.allowed_actions)
    || !v.allowed_actions.every((a) => typeof a === "string" && actions.includes(a))) return false;
  if (v.kind !== "text") return v.task === null && uuid(v.generation_id);
  if (!tasks.includes(String(v.task)) || v.generation_id !== null) return false;
  if (v.task === "result_review") return uuid(v.composite_id) && v.slot_draft_id === null && v.revision_draft_id === null;
  return uuid(v.slot_draft_id) && v.composite_id === null
    && (v.task === "prompt_rewrite" ? uuid(v.revision_draft_id) : v.revision_draft_id === null);
}

export function isWorkflowOperationReceipt(v: unknown, root: string, environment?: string): v is WorkflowOperationReceipt {
  return object(v) && hash(v.environment) && (environment === undefined || v.environment === environment)
    && v.set_id === root && uuid(v.context_id) && uuid(v.item_id) && uuid(v.operation_id)
    && isWorkflowOperation(v.operation) && v.operation.kind === "text" && v.operation_id === v.operation.id
    && (v.operation.task === "result_review" ? v.accepted_draft_version === null : positive(v.accepted_draft_version))
    && (v.operation.task === "prompt_rewrite" ? positive(v.accepted_revision_version) : v.accepted_revision_version === null);
}

export function workflowExecutionWriteResponse(value: unknown, route: string, environment?: string): boolean | null {
  const p = route.split(":");
  if (p[0] !== "image_sets" || !uuid(p[1])) return null;
  if (p.length === 6 && p[2] === "workflow" && p[5] === "analyses") {
    return uuid(p[3]) && uuid(p[4]) && isWorkflowOperationReceipt(value, p[1], environment)
      && value.context_id === p[3] && value.item_id === p[4] && value.operation.task === "reference_analysis";
  }
  if (p.length === 5 && ((p[2] === "image-revisions" && p[4] === "prompt-rewrites") || (p[2] === "composites" && p[4] === "reviews"))) {
    return uuid(p[3]) && isWorkflowOperationReceipt(value, p[1], environment)
      && (p[2] === "image-revisions" ? value.operation.task === "prompt_rewrite" && value.operation.revision_draft_id === p[3]
        : value.operation.task === "result_review" && value.operation.composite_id === p[3]);
  }
  if (p.length === 5 && p[2] === "workflow-operations" && actions.includes(p[4])) {
    return uuid(p[3]) && isWorkflowOperationReceipt(value, p[1], environment)
      && (p[4] === "retry" ? value.operation.parent_operation_id === p[3] && value.operation_id !== p[3] : value.operation_id === p[3]);
  }
  return null;
}

export function isWorkflowStatus(v: unknown, root: string, context: string): v is WorkflowStatus {
  if (!object(v) || !hash(v.environment) || v.set_id !== root || v.context_id !== context || !hash(v.status_revision)
    || typeof v.source_current !== "boolean" || !Array.isArray(v.items) || v.items.length > 10) return false;
  return v.items.every((s: unknown) => object(s) && uuid(s.item_id) && uuid(s.draft_id) && positive(s.draft_row_version)
    && typeof s.artifact_revision === "number" && Number.isSafeInteger(s.artifact_revision) && s.artifact_revision >= 0
    && idOrNull(s.latest_prompt_version_id) && idOrNull(s.latest_review_id)
    && object(s.preparation_admission) && typeof s.preparation_admission.can_submit === "boolean"
    && typeof s.preparation_admission.requires_acknowledgement === "boolean"
    && (s.rewrite_admission === undefined || object(s.rewrite_admission) && typeof s.rewrite_admission.can_submit === "boolean"
      && typeof s.rewrite_admission.requires_acknowledgement === "boolean")
    && (s.preparation === null || isWorkflowOperation(s.preparation) && ["reference_analysis", "prompt_rewrite"].includes(String(s.preparation.task)))
    && (s.image === null || isWorkflowOperation(s.image) && s.image.kind !== "text")
    && (s.review === null || isWorkflowOperation(s.review) && s.review.task === "result_review"))
    && new Set(v.items.map((s) => s.item_id)).size === v.items.length;
}
