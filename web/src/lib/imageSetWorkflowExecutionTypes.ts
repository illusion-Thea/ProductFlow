import type { ImageSetWorkflowScope } from "./imageSetWorkflowTypes";

export type WorkflowTask = "reference_analysis" | "prompt_rewrite" | "result_review";
export type WorkflowAction = "cancel" | "retry" | "close-wait" | "resume-local" | "end-local";
export interface WorkflowOperationSummary {
  id: string;
  task: WorkflowTask | null;
  kind: "text" | "image" | "local_composition";
  state: "queued" | "running" | "dispatch_blocked" | "awaiting_local_decision" | "succeeded" | "failed" | "unknown" | "cancelled";
  row_version: number;
  phase: string;
  slot_draft_id: string | null;
  revision_draft_id: string | null;
  composite_id: string | null;
  generation_id: string | null;
  parent_operation_id: string | null;
  wait_closed: boolean;
  cancel_requested: boolean;
  allowed_actions: WorkflowAction[];
  error: string | null;
  request_id: string | null;
  request_outcome: string | null;
  cost_state: string | null;
  is_mock: boolean | null;
}
export interface WorkflowOperationReceipt extends ImageSetWorkflowScope {
  operation_id: string;
  accepted_draft_version: number | null;
  accepted_revision_version: number | null;
  operation: WorkflowOperationSummary;
}
export interface WorkflowStatus {
  environment: string;
  set_id: string;
  context_id: string;
  source_current: boolean;
  status_revision: string;
  items: Array<{
    item_id: string;
    draft_id: string;
    draft_row_version: number;
    artifact_revision: number;
    latest_prompt_version_id: string | null;
    latest_review_id: string | null;
    rewrite_admission?: { can_submit: boolean; requires_acknowledgement: boolean };
    preparation_admission: { can_submit: boolean; requires_acknowledgement: boolean };
    preparation: WorkflowOperationSummary | null;
    image: WorkflowOperationSummary | null;
    review: WorkflowOperationSummary | null;
  }>;
}
export interface WorkflowAnalysisSubmit {
  expected_draft_id: string;
  expected_draft_version: number;
  acknowledge_possible_duplicate_charge?: boolean;
}
export interface WorkflowRewriteSubmit extends WorkflowAnalysisSubmit {
  expected_revision_version: number;
}
