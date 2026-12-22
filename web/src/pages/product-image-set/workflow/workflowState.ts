import type { ImageSetSlotDraft } from "../../../lib/imageSetWorkflowTypes";
import type { WorkflowAction, WorkflowOperationSummary, WorkflowStatus } from "../../../lib/imageSetWorkflowExecutionTypes";

export type WorkflowStep = 0 | 1 | 2 | 3;
export type WorkflowSlotStatus = WorkflowStatus["items"][number];

export function retryAcknowledged(action: WorkflowAction, state?: WorkflowOperationSummary["state"], risk = false) {
  return action === "retry" && (state === "unknown" || risk);
}

export function workflowRunning(operation: WorkflowOperationSummary | null | undefined) {
  return Boolean(operation && ["queued", "running"].includes(operation.state));
}
export function needsManualPlanSave(draft?: ImageSetSlotDraft) {
  return Boolean(draft?.reference_asset_id && !draft.selected_prompt_version_id && (draft.copy || draft.visual_prompt));
}
export function shouldPollWorkflow(status?: WorkflowStatus) {
  // Existing generation status owns image polling; this page adds only independent text polling.
  return Boolean(status?.items.some((item) => [item.preparation, item.review].some(workflowRunning)));
}
export function workflowProgress(draft?: ImageSetSlotDraft, slot?: WorkflowSlotStatus, hasCurrentResult = false,
  hasCurrentCandidate = false): WorkflowStep {
  if (hasCurrentResult && slot?.image?.state === "succeeded") return 3;
  if (!draft?.reference_asset_id) return 0;
  if (draft?.confirmed_prompt_version_id) return 2;
  if (draft?.selected_prompt_version_id || hasCurrentCandidate) return 1;
  return 0;
}
export function workflowDraftKey(environment: string, root: string, context: string, item: string, draft: string) {
  return `productflow.workflow.draft:${environment}:${root}:${context}:${item}:${draft}`;
}
export interface WorkflowDraftInput {
  draftId: string;
  baseVersion: number;
  referenceId: string | null;
  copy: string;
  prompt: string;
  dirty: boolean;
}
export function draftInput(server: ImageSetSlotDraft): WorkflowDraftInput {
  return { draftId: server.id, baseVersion: server.row_version, referenceId: server.reference_asset_id,
    copy: server.copy, prompt: server.visual_prompt, dirty: false };
}
export function restoreWorkflowDraft(raw: string | null, server: ImageSetSlotDraft): WorkflowDraftInput {
  if (!raw) return draftInput(server);
  try {
    const value: unknown = JSON.parse(raw);
    if (value && typeof value === "object" && "draftId" in value && value.draftId === server.id
      && "baseVersion" in value && typeof value.baseVersion === "number" && Number.isSafeInteger(value.baseVersion) && value.baseVersion > 0
      && "referenceId" in value && (value.referenceId === null || typeof value.referenceId === "string")
      && "copy" in value && typeof value.copy === "string" && "prompt" in value && typeof value.prompt === "string"
      && "dirty" in value && value.dirty === true) return value as WorkflowDraftInput;
  } catch { /* Keep invalid backup bytes for inspection; they cannot replace a server draft. */ }
  return draftInput(server);
}
