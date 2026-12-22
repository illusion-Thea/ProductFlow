import { normalizeApiErrorDetail } from "./apiErrors";
import { isReferenceGenerationPreflight, type ReferenceGenerationInput, type ReferenceGenerationConfirm,
  type ReferenceGenerationPreflight, type ReferenceGenerationReceipt } from "./imageSetReferenceGeneration";
import { isWorkflowCapabilities, isWorkflowContext, isWorkflowDraft, isWorkflowReference, isWorkflowPrompt } from "./imageSetWorkflowContracts";
import { isWorkflowOperationReceipt, isWorkflowStatus } from "./imageSetWorkflowExecutionContracts";
import { isResultReview, isResultReviewStatus, type ResultReview, type ResultReviewStatus } from "./imageSetReview";
import type { WorkflowAction, WorkflowAnalysisSubmit, WorkflowOperationReceipt, WorkflowRewriteSubmit, WorkflowStatus } from "./imageSetWorkflowExecutionTypes";
import type { ImageSetWorkflowCapabilities, ImageSetWorkflowContext, ImageSetReferenceAsset,
  ImageSetSlotDraft, ImageSetSlotDraftPatch, WorkflowPlanWrite, WorkflowPromptVersion } from "./imageSetWorkflowTypes";
import { isImageSetExports } from "./imageSetExportContracts";
import type { ImageSetExports, ImageSetExportSize } from "./imageSetExportTypes";
import { beginImageSetIntent, clearImageSetIntent, isImageSetIntentResponse, readImageSetIntent, readImageSetIntents } from "./imageSetIntent";
import type { ImageSetIntentScope } from "./imageSetIntentScope";
import type { ImageSetDraft, ImageSetDetail, ImageSetSummary, ImageSetStatus, ImageSetAccepted, ImageSetAction, ImageSetAnalysis } from "./types";
import type { ImageSetPlanEdit, ImageSetPlanResponse, ImageSetPlanVersion } from "./types";
import type { ImageSetFeedback, ImageSetFeedbackEvent, ImageSetFeedbackResponse, ImageSetSelection,
  ImageSetSelectionEvent, ImageSetRevisionDraft, ImageSetRevisionInput, ImageSetRevisionAccepted } from "./types";
import type { ImageSetGeneration, ImageSetGenerationSummary, ImageSetGenerationStatus, ImageSetImageOperation,
  ImageSetGenerationAction, ImageSetComposite, ImageSetCompositionDraft, ImageSetCompositionInput, ImageSetCompositionAccepted } from "./types";
import { clearExecutionIntent, executionIntent, executionPayloadHash, readExecutionIntent } from "./executionIntent";
import type { ExecutionIntent } from "./executionIntent";
import type { ExecutionRequestOutcome, SubmissionResolution } from "./types";
import type { ExecutionAction, ExecutionSummary, PrototypeDraft, PrototypeExperiment, PrototypePlan, PrototypeStatus, PrototypeTask } from "./types";
import type {
  MaskAsset,
  MaskInput,
  CompositionDraft,
  CompositionDraftInput,
  CompositionParameters,
  CompositionTemplate,
  CopyPayloadV2,
  ApplyWorkflowTemplateGroupInput,
  CanvasTemplateSummary,
  CanvasTemplateListResponse,
  ConfigResponse,
  ConfigUpdateRequest,
  CopySetUpdateRequest,
  DuplicateWorkflowNodeGroupInput,
  GalleryEntry,
  GalleryFilters,
  GallerySkuOption,
  UpdateGallerySkuInput,
  GalleryEntryListResponse,
  GenerationQueueOverview,
  CreateUserTemplateGroupInput,
  CreateProductInput,
  ImageSessionDetail,
  ImageSessionListResponse,
  ImageSessionStatus,
  ImageToolOptions,
  ProductDetail,
  ProductHistory,
  ProviderBinding,
  ProviderBindingUpdateRequest,
  ProviderConfigResponse,
  ProviderProfile,
  ProviderProfileCreateRequest,
  ProviderProfileUpdateRequest,
  ProductWorkflow,
  ProductWorkflowStatus,
  ProductWritebackResponse,
  ProductListResponse,
  RuntimeConfig,
  SettingsLockState,
  SettingsExportPayload,
  SettingsImportCommitResponse,
  SettingsImportPreviewResponse,
  SessionState,
  UpdateUserTemplateGroupInput,
} from "./types";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ?? "";
type ImageSetWriteResult = ImageSetDetail | ImageSetAccepted | ImageSetPlanResponse | ImageSetGeneration
  | ImageSetCompositionDraft | ImageSetCompositionAccepted | ImageSetFeedbackResponse | ImageSetSelection
  | ImageSetRevisionDraft | ImageSetRevisionAccepted | ImageSetExports
  | ImageSetWorkflowContext | ImageSetReferenceAsset | ImageSetSlotDraft | WorkflowOperationReceipt | ReferenceGenerationReceipt;
export const verificationEnvironment = import.meta.env.VITE_VERIFICATION_ENVIRONMENT_ID as string | undefined;

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: unknown) {
    const message = normalizeApiErrorDetail(detail);
    super(message);
    this.status = status;
    this.detail = message;
  }
}

export class PendingSubmissionError extends ApiError {
  constructor(readonly originalPayload: unknown, readonly resume: () => Promise<unknown>) {
    super(409, "submission_unresolved：上次提交尚未确认，请先恢复原提交。当前修改仍保留。");
  }
}

export class MissingSubmissionPayloadError extends ApiError {
  constructor(readonly resolve: () => Promise<SubmissionResolution>) {
    super(409, "submission_unresolved：原提交内容不可用，请先核验原提交。当前修改仍保留。");
  }
}

export class RecoveredSubmissionError extends ApiError {
  constructor(readonly result: unknown) {
    super(409, "previous_submission_recovered：上次提交已恢复；当前修改仍保留，请确认后再次提交。");
  }
}

function toApiUrl(path: string): string {
  if (path.startsWith("http://") || path.startsWith("https://")) {
    return path;
  }
  return `${API_BASE_URL}${path}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(toApiUrl(path), {
    ...init,
    credentials: "include",
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...init?.headers,
    },
  });

  if (!response.ok) {
    let detail = "请求失败";
    try {
      const payload = (await response.json()) as { detail?: unknown };
      detail = normalizeApiErrorDetail(payload.detail, detail);
    } catch {
      detail = response.statusText || detail;
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

async function verifyExecutionEnvironment(): Promise<void> {
  const identity = await request<{ environment_id: string; stub_only: boolean }>("/api/verification-context");
  if (identity.environment_id !== verificationEnvironment || !identity.stub_only) throw new ApiError(409, "verification_environment_mismatch");
}

async function resolveOriginalSubmission(storageKey: string, scope: string, intent: ExecutionIntent): Promise<SubmissionResolution> {
  await verifyExecutionEnvironment();
  const current = readExecutionIntent(sessionStorage, storageKey);
  if (current?.key !== intent.key || current.payloadHash !== intent.payloadHash) {
    throw new ApiError(409, "submission_already_resolved：原提交已处理，请刷新查看结果。");
  }
  const [root_kind, root_id, action] = scope.split(":");
  const outcome = await request<ExecutionRequestOutcome>(`/api/execution-requests/${intent.key}/resolve`, {
    method: "POST", body: JSON.stringify({ root_kind, root_id, action, payload_sha256: intent.payloadHash }),
  });
  if (outcome.status !== "closed" && (outcome.status !== "committed" || outcome.response === undefined
    || !Number.isInteger(outcome.response_status) || outcome.response_status < 200 || outcome.response_status >= 300)) {
    throw new ApiError(503, "submission_unresolved_retry_same_key");
  }
  clearExecutionIntent(sessionStorage, storageKey, intent.key);
  return outcome;
}

async function controlledWrite<T>(path: string, scope: string, payload: unknown, method = "POST", recoveryKey?: string): Promise<T> {
  if (!verificationEnvironment) return request(path, { method, body: JSON.stringify(payload) });
  await verifyExecutionEnvironment();
  const storageKey = `productflow.execution:${verificationEnvironment}:${scope}`;
  const [root_kind, root_id, action] = scope.split(":");
  const query = new URLSearchParams({ root_kind, root_id, action });
  const saved = readExecutionIntent(sessionStorage, storageKey);
  if (recoveryKey && saved?.key !== recoveryKey) throw new ApiError(409, "submission_already_resolved：原提交已处理，请刷新查看结果。");
  if (saved) {
    // After reload, the server version may already have advanced. Reconcile the
    // old intent before comparing new UI state; never create a replacement key.
    const status = await request<ExecutionRequestOutcome<T>>(`/api/execution-requests/${saved.key}?${query}`);
    if (status.status === "closed") {
      clearExecutionIntent(sessionStorage, storageKey, saved.key);
      throw new ApiError(409, "submission_closed：原提交已关闭，当前修改仍保留，请确认后再次提交。");
    }
    if (status.status === "committed" && status.response !== undefined) {
      clearExecutionIntent(sessionStorage, storageKey, saved.key);
      if (saved.payloadHash !== await executionPayloadHash(payload)) {
        throw new RecoveredSubmissionError(status.response);
      }
      return status.response;
    }
    if (saved.payloadHash !== await executionPayloadHash(payload)) {
      if (saved.payload === undefined) throw new MissingSubmissionPayloadError(() => resolveOriginalSubmission(storageKey, scope, saved));
      throw new PendingSubmissionError(saved.payload, () => controlledWrite(path, scope, saved.payload, method, saved.key));
    }
  }
  // A concurrent reconciliation may clear the store while lookup is in flight.
  // Keep the captured key; recovery must never mint a replacement submission.
  const intent = saved ?? await executionIntent(sessionStorage, storageKey, payload);
  try {
    const result = await request<T>(path, { method, body: JSON.stringify(payload), headers: { "Idempotency-Key": intent.key } });
    clearExecutionIntent(sessionStorage, storageKey, intent.key);
    return result;
  } catch (error) {
    if (error instanceof ApiError && error.status < 500) clearExecutionIntent(sessionStorage, storageKey, intent.key);
    else {
      let status: ExecutionRequestOutcome<T>;
      try {
        status = await request<ExecutionRequestOutcome<T>>(`/api/execution-requests/${intent.key}?${query}`);
      } catch { throw error; /* Keep the original key after an unavailable lookup. */ }
      if (status.status === "committed" && status.response !== undefined) {
        clearExecutionIntent(sessionStorage, storageKey, intent.key);
        return status.response;
      }
      if (status.status === "closed") {
        clearExecutionIntent(sessionStorage, storageKey, intent.key);
        throw new ApiError(409, "submission_closed：原提交已关闭，当前修改仍保留，请确认后再次提交。");
      }
    }
    throw error;
  }
}

function retainedSubmissionRecovery(path: string, scope: string): ApiError | null {
  if (!verificationEnvironment) return null;
  const storageKey = `productflow.execution:${verificationEnvironment}:${scope}`;
  let saved: ExecutionIntent | null;
  try { saved = readExecutionIntent(sessionStorage, storageKey); }
  catch { return new ApiError(409, "submission_unresolved：无法读取原提交记录，当前修改仍保留。"); }
  if (!saved) return null;
  // Discovery is read-only and independent of the template catalog. Only an
  // explicit recovery action may reconcile/replay this captured original key.
  const original = saved;
  return original.payload === undefined
    ? new MissingSubmissionPayloadError(() => resolveOriginalSubmission(storageKey, scope, original))
    : new PendingSubmissionError(original.payload, () => controlledWrite(path, scope, original.payload, "POST", original.key));
}

async function imageSetWrite<T>(path: string, route: string, payload: unknown, method = "POST", form?: FormData,
  scope?: ImageSetIntentScope): Promise<T> {
  const context = await request<{ environment: string }>("/api/image-sets/requests/context");
  const intent = await beginImageSetIntent(sessionStorage, context.environment, route, payload, scope);
  try {
    const response = await request<T>(path, { method, body: form ?? JSON.stringify(payload),
      headers: { "Idempotency-Key": intent.key, "X-Image-Set-Environment": intent.environment } });
    if (!isImageSetIntentResponse(response, intent)) throw new ApiError(503, "套图提交响应不完整，请核验原提交。");
    clearImageSetIntent(sessionStorage, intent.key);
    return response;
  } catch (error) {
    // A received client rejection is definite. A timeout/5xx retains the original
    // intent until explicit server-side resolution; there is no automatic replay.
    if (error instanceof ApiError && error.status >= 400 && error.status < 500) clearImageSetIntent(sessionStorage, intent.key);
    throw error;
  }
}

export const api = {
  async preflightReferenceGeneration(context: ImageSetWorkflowContext, itemId: string, payload: ReferenceGenerationInput): Promise<ReferenceGenerationPreflight> {
    const result = await request<unknown>(`/api/image-sets/${context.set_id}/workflow-contexts/${context.id}/items/${itemId}/generation/preflight`, {
      method: "POST", headers: { "X-Image-Set-Environment": context.environment }, body: JSON.stringify(payload),
    });
    if (!isReferenceGenerationPreflight(result, context.set_id, context.id, itemId, context.environment)
      || result.draft_id !== payload.expected_draft_id || result.draft_row_version !== payload.expected_row_version
      || result.prompt_version_id !== payload.prompt_version_id || result.images.length !== payload.selected_asset_ids.length
      || !result.images.every((a) => payload.selected_asset_ids.includes(a.asset_id))) throw new ApiError(503, "生成预检响应不匹配，请重新核对。");
    return result;
  },
  getReferenceGeneration(context: ImageSetWorkflowContext): Promise<ImageSetGenerationStatus | null> {
    return request(`/api/image-sets/${context.set_id}/workflow-contexts/${context.id}/generation`, {
      headers: { "X-Image-Set-Environment": context.environment },
    });
  },
  confirmReferenceGeneration(context: ImageSetWorkflowContext, itemId: string, payload: ReferenceGenerationConfirm,
    firstRound: boolean): Promise<ReferenceGenerationReceipt> {
    return imageSetWrite(`/api/image-sets/${context.set_id}/workflow-contexts/${context.id}/items/${itemId}/generation/confirm`,
      `image_sets:${context.set_id}:workflow:${context.id}:${itemId}:generate`, payload, "POST", undefined,
      { rootId: context.set_id, contextId: context.id, itemId, group: firstRound ? "shared" : "image" });
  },
  submitImageSetReferenceAnalysis(id: string, contextId: string, itemId: string, payload: WorkflowAnalysisSubmit): Promise<WorkflowOperationReceipt> {
    return imageSetWrite(`/api/image-sets/${id}/workflow-contexts/${contextId}/items/${itemId}/analyses`,
      `image_sets:${id}:workflow:${contextId}:${itemId}:analyses`, payload);
  },
  submitImageSetPromptRewrite(id: string, revisionId: string, payload: WorkflowRewriteSubmit, scope?: ImageSetIntentScope): Promise<WorkflowOperationReceipt> {
    return imageSetWrite(`/api/image-sets/${id}/image-revisions/${revisionId}/prompt-rewrites`,
      `image_sets:${id}:image-revisions:${revisionId}:prompt-rewrites`, payload, "POST", undefined, scope);
  },
  submitImageSetResultReview(id: string, compositeId: string, acknowledge = false, includeReference = false, scope?: ImageSetIntentScope): Promise<WorkflowOperationReceipt> {
    return imageSetWrite(`/api/image-sets/${id}/composites/${compositeId}/reviews`,
      `image_sets:${id}:composites:${compositeId}:reviews`, { acknowledge_possible_duplicate_charge: acknowledge, include_reference: includeReference }, "POST", undefined, scope);
  },
  async getImageSetReviewStatus(context: ImageSetWorkflowContext, itemId: string, compositeId: string): Promise<ResultReviewStatus> {
    const result = await request<unknown>(`/api/image-sets/${context.set_id}/composites/${compositeId}/review-status`);
    if (!isResultReviewStatus(result, context, itemId, compositeId)) throw new ApiError(503, "图片检查状态不匹配，请核验当前版本。");
    return result;
  },
  async listImageSetReviews(context: ImageSetWorkflowContext, itemId: string, compositeId: string, sha: string, offset = 0): Promise<ResultReview[]> {
    const result = await request<unknown>(`/api/image-sets/${context.set_id}/composites/${compositeId}/reviews?offset=${offset}&limit=20`);
    if (!Array.isArray(result) || result.length > 20 || !result.every((row) => isResultReview(row, context, itemId, compositeId, sha))
      || new Set(result.map((row) => row.id)).size !== result.length) throw new ApiError(503, "检查报告与图片版本不匹配，请刷新核验。");
    return result;
  },
  async getImageSetWorkflowStatus(id: string, contextId: string): Promise<WorkflowStatus> {
    const result = await request<unknown>(`/api/image-sets/${id}/workflow-contexts/${contextId}/status`);
    if (!isWorkflowStatus(result, id, contextId)) throw new ApiError(503, "本稿执行状态响应不匹配，请刷新核验。");
    return result;
  },
  async getImageSetWorkflowOperation(id: string, operationId: string): Promise<WorkflowOperationReceipt> {
    const result = await request<unknown>(`/api/image-sets/${id}/workflow-operations/${operationId}`);
    if (!isWorkflowOperationReceipt(result, id) || result.operation_id !== operationId) throw new ApiError(503, "单图操作响应不匹配，请核验原提交。");
    return result;
  },
  actOnImageSetWorkflowOperation(id: string, operationId: string, action: WorkflowAction, version: number,
    acknowledge = false, reason = "", scope?: ImageSetIntentScope): Promise<WorkflowOperationReceipt> {
    return imageSetWrite(`/api/image-sets/${id}/workflow-operations/${operationId}/${action}`,
      `image_sets:${id}:workflow-operations:${operationId}:${action}`, { expected_operation_version: version,
        acknowledge_possible_duplicate_charge: acknowledge, reason }, "POST", undefined, scope);
  },
  async getImageSetWorkflowCapabilities(): Promise<ImageSetWorkflowCapabilities> {
    const result = await request<unknown>("/api/image-sets/workflow-capabilities");
    if (!isWorkflowCapabilities(result)) throw new ApiError(503, "目标图工作流配置暂不可用，请稍后刷新。");
    return result;
  },
  createImageSetWorkflowContext(id: string, expectedRowVersion: number): Promise<ImageSetWorkflowContext> {
    return imageSetWrite(`/api/image-sets/${id}/workflow-contexts`, `image_sets:${id}:workflow-contexts`,
      { expected_row_version: expectedRowVersion });
  },
  imageSetAssetPreviewUrl(id: string, assetId: string): string {
    return toApiUrl(`/api/image-sets/${id}/assets/${assetId}/preview`);
  },
  async listImageSetWorkflowContexts(id: string, offset = 0): Promise<ImageSetWorkflowContext[]> {
    const result = await request<unknown>(`/api/image-sets/${id}/workflow-contexts?offset=${offset}&limit=20`);
    if (!Array.isArray(result) || !result.every((value) => isWorkflowContext(value, id))) {
      throw new ApiError(503, "本稿上下文响应不完整，请刷新重试。");
    }
    return result;
  },
  async getImageSetWorkflowContext(id: string, contextId: string): Promise<ImageSetWorkflowContext> {
    const result = await request<unknown>(`/api/image-sets/${id}/workflow-contexts/${contextId}`);
    if (!isWorkflowContext(result, id) || result.id !== contextId) throw new ApiError(503, "本稿上下文响应不匹配，请刷新重试。");
    return result;
  },
  async getImageSetSlotDraft(id: string, contextId: string, itemId: string): Promise<ImageSetSlotDraft> {
    const result = await request<unknown>(`/api/image-sets/${id}/workflow-contexts/${contextId}/items/${itemId}/draft`);
    if (!isWorkflowDraft(result, id, contextId, itemId)) throw new ApiError(503, "图片草稿响应不匹配，请刷新重试。");
    return result;
  },
  saveImageSetSlotDraft(id: string, contextId: string, itemId: string, payload: ImageSetSlotDraftPatch): Promise<ImageSetSlotDraft> {
    return imageSetWrite(`/api/image-sets/${id}/workflow-contexts/${contextId}/items/${itemId}/draft`,
      `image_sets:${id}:workflow:${contextId}:${itemId}:save`, payload, "PATCH");
  },
  async listImageSetSlotPrompts(id: string, contextId: string, itemId: string, offset = 0): Promise<WorkflowPromptVersion[]> {
    const result = await request<unknown>(`/api/image-sets/${id}/workflow-contexts/${contextId}/items/${itemId}/prompt-versions?offset=${offset}&limit=20`);
    if (!Array.isArray(result) || !result.every((v) => isWorkflowPrompt(v, id, contextId, itemId))) {
      throw new ApiError(503, "方案历史响应不完整，请刷新核验。");
    }
    return result;
  },
  changeImageSetReferencePlan(id: string, contextId: string, itemId: string,
    action: "prompt-selection" | "plan-confirmations", payload: WorkflowPlanWrite): Promise<ImageSetSlotDraft> {
    return imageSetWrite(`/api/image-sets/${id}/workflow-contexts/${contextId}/items/${itemId}/${action}`,
      `image_sets:${id}:workflow:${contextId}:${itemId}:${action}`, payload);
  },
  async uploadImageSetReference(id: string, file: File | null, scope?: ImageSetIntentScope): Promise<ImageSetReferenceAsset> {
    if (!file) throw new ApiError(400, "请先选择目标图。");
    const form = new FormData();
    form.append("image", file);
    const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
    return imageSetWrite(`/api/image-sets/${id}/reference-assets`, `image_sets:${id}:reference-assets`, { image: {
      filename: file.name.replace(/\\/g, "/").split("/").at(-1),
      mime_type: (file.type || "application/octet-stream").split(";", 1)[0].trim().toLowerCase(), byte_size: file.size,
      sha256: Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join(""),
    } }, "POST", form, scope);
  },
  async getImageSetReference(id: string, referenceId: string): Promise<ImageSetReferenceAsset> {
    const result = await request<unknown>(`/api/image-sets/${id}/reference-assets/${referenceId}`);
    if (!isWorkflowReference(result, id) || result.id !== referenceId) throw new ApiError(503, "目标图响应不匹配，请刷新重试。");
    return result;
  },
  async getImageSetExports(id: string, compositeId: string): Promise<ImageSetExports> {
    const result = await request<unknown>(`/api/image-sets/${id}/composites/${compositeId}/exports`);
    if (!isImageSetExports(result, id, compositeId)) throw new ApiError(503, "导出规格响应不完整，请刷新重试。");
    return result;
  },
  prepareImageSetExports(id: string, compositeId: string, specIds: ImageSetExportSize[]): Promise<ImageSetExports> {
    return imageSetWrite(`/api/image-sets/${id}/composites/${compositeId}/exports`,
      `image_sets:${id}:composites:${compositeId}:exports`, { spec_ids: specIds });
  },
  async downloadImageSetFile(path: string): Promise<Blob> {
    const response = await fetch(toApiUrl(path), { credentials: "include", cache: "no-store" });
    if (!response.ok) {
      let detail: unknown = "下载失败，请重试。";
      try { detail = (await response.json()).detail ?? detail; } catch { /* Use the readable fallback. */ }
      throw new ApiError(response.status, detail);
    }
    return response.blob();
  },
  getVerifiedSession(): Promise<SessionState> { return request("/api/auth/verified-session"); },
  loginVerifiedSession(adminKey: string): Promise<{ ok: boolean }> {
    return request("/api/auth/verified-session", { method: "POST", body: JSON.stringify({ admin_key: adminKey }) });
  },
  pendingImageSetWrite(key?: string) { return readImageSetIntent(sessionStorage, key); },
  pendingImageSetWrites() { return readImageSetIntents(sessionStorage); },
  async resolveImageSetWrite(key?: string): Promise<ExecutionRequestOutcome<ImageSetWriteResult>> {
    const intent = readImageSetIntent(sessionStorage, key);
    if (!intent) throw new ApiError(409, "上次提交已核验，请刷新查看结果。");
    const outcome = await request<ExecutionRequestOutcome<ImageSetWriteResult>>(
      `/api/image-sets/requests/${intent.key}/resolve`, { method: "POST", body: JSON.stringify({
        route: intent.route, payload_sha256: intent.payloadHash, environment: intent.environment,
      }) },
    );
    if (outcome.status !== "closed" && !(outcome.status === "committed" && isImageSetIntentResponse(outcome.response, intent)
      && Number.isInteger(outcome.response_status) && outcome.response_status >= 200 && outcome.response_status < 300)) {
      throw new ApiError(503, "提交尚未核验，请稍后使用同一提交编号核验。");
    }
    clearImageSetIntent(sessionStorage, intent.key);
    return outcome;
  },
  listImageSets(offset = 0): Promise<{ items: ImageSetSummary[]; total: number }> {
    return request(`/api/image-sets?offset=${offset}&limit=30`);
  },
  getImageSet(id: string): Promise<ImageSetDetail> { return request(`/api/image-sets/${id}`); },
  getImageSetStatus(id: string): Promise<ImageSetStatus> { return request(`/api/image-sets/${id}/status`); },
  listImageSetAnalyses(id: string, offset = 0): Promise<ImageSetAnalysis[]> {
    return request(`/api/image-sets/${id}/analyses?offset=${offset}&limit=30`);
  },
  saveImageSet(draft: ImageSetDraft, current?: ImageSetDetail): Promise<ImageSetDetail> {
    return current ? imageSetWrite(`/api/image-sets/${current.id}`, `image_sets:${current.id}:update`,
      { draft, title: current.title, expected_row_version: current.row_version }, "PATCH")
      : imageSetWrite("/api/image-sets", "image_sets:create", { draft, title: null });
  },
  async uploadImageSetAssets(current: ImageSetDetail, files: File[], replace?: string): Promise<ImageSetDetail> {
    const form = new FormData();
    const images = await Promise.all(files.map(async (file) => {
      form.append("images", file);
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      return { filename: file.name, mime_type: file.type,
        sha256: Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("") };
    }));
    form.set("expected_row_version", String(current.row_version));
    if (replace) form.set("replace_asset_id", replace);
    return imageSetWrite(`/api/image-sets/${current.id}/assets`, `image_sets:${current.id}:assets`,
      { expected_row_version: current.row_version, replace_asset_id: replace ?? null, images }, "POST", form);
  },
  removeImageSetAsset(current: ImageSetDetail, assetId: string): Promise<ImageSetDetail> {
    return imageSetWrite(`/api/image-sets/${current.id}/assets/${assetId}`, `image_sets:${current.id}:assets:${assetId}:remove`,
      { expected_row_version: current.row_version }, "DELETE");
  },
  analyzeImageSet(current: ImageSetDetail, acknowledge = false): Promise<ImageSetAccepted> {
    return imageSetWrite(`/api/image-sets/${current.id}/analyses`, `image_sets:${current.id}:analyses`,
      { expected_row_version: current.row_version, acknowledge_possible_duplicate_charge: acknowledge });
  },
  getImageSetPlan(id: string, language: ImageSetDraft["language"]): Promise<ImageSetPlanResponse> {
    return request(`/api/image-sets/${id}/plans?language=${language}`);
  },
  listImageSetPlans(id: string, language: ImageSetDraft["language"], offset = 0): Promise<ImageSetPlanVersion[]> {
    return request(`/api/image-sets/${id}/plans/history?language=${language}&offset=${offset}&limit=30`);
  },
  saveImageSetPlan(current: ImageSetDetail, expectedPlanId: string | null, items: ImageSetPlanEdit[]): Promise<ImageSetPlanResponse> {
    return imageSetWrite(`/api/image-sets/${current.id}/plans`, `image_sets:${current.id}:plans`, {
      expected_row_version: current.row_version, expected_plan_id: expectedPlanId,
      edits: { language: current.draft.language, items },
    });
  },
  planImageSet(current: ImageSetDetail, acknowledge = false): Promise<ImageSetAccepted> {
    return imageSetWrite(`/api/image-sets/${current.id}/planning`, `image_sets:${current.id}:planning`,
      { expected_row_version: current.row_version, acknowledge_possible_duplicate_charge: acknowledge });
  },
  selectImageSetPlan(current: ImageSetDetail, expectedPlanId: string | null, selectedVersionId: string): Promise<ImageSetPlanResponse> {
    return imageSetWrite(`/api/image-sets/${current.id}/plan-selection`, `image_sets:${current.id}:plan-selection`, {
      expected_row_version: current.row_version, expected_plan_id: expectedPlanId, selected_version_id: selectedVersionId,
    });
  },
  imageSetAction(current: ImageSetStatus, action: ImageSetAction, acknowledge = false): Promise<ImageSetAccepted> {
    if (!current.operation) return Promise.reject(new ApiError(409, "文本操作不存在"));
    return imageSetWrite(`/api/image-sets/${current.id}/operations/${current.operation.id}/${action}`,
      `image_sets:${current.id}:${current.operation.id}:${action}`,
      { expected_row_version: current.row_version, expected_operation_version: current.operation.row_version,
        acknowledge_possible_duplicate_charge: acknowledge });
  },
  toApiUrl,
  listImageSetGenerations(id: string, offset = 0): Promise<ImageSetGenerationSummary[]> {
    return request(`/api/image-sets/${id}/generations?offset=${offset}&limit=20`);
  },
  getImageSetGeneration(id: string, round: string): Promise<ImageSetGeneration> {
    return request(`/api/image-sets/${id}/generations/${round}`);
  },
  getImageSetGenerationStatus(id: string, round: string): Promise<ImageSetGenerationStatus> {
    return request(`/api/image-sets/${id}/generations/${round}/status`);
  },
  getActiveImageSetGeneration(id: string): Promise<ImageSetGenerationStatus | null> {
    return request(`/api/image-sets/${id}/generations/active`);
  },
  generateImageSet(current: ImageSetDetail, planId: string, acknowledge = false, positionKey?: string): Promise<ImageSetGeneration> {
    return imageSetWrite(`/api/image-sets/${current.id}/generations`, `image_sets:${current.id}:generations`, {
      expected_row_version: current.row_version, plan_version_id: planId, language: current.draft.language,
      acknowledge_possible_duplicate_charge: acknowledge,
      ...(positionKey ? { position_key: positionKey } : {}),
    });
  },
  saveImageSetSlot(round: ImageSetGeneration, positionId: string, version: number, copy: string, prompt: string): Promise<ImageSetGeneration> {
    return imageSetWrite(`/api/image-sets/${round.image_set_id}/generations/${round.id}/items/${positionId}`,
      `image_sets:${round.image_set_id}:slots:${round.id}:${positionId}:save`,
      { expected_item_version: version, copy, prompt }, "PATCH");
  },
  confirmImageSetSlot(round: ImageSetGeneration, positionId: string, version: number, acknowledge: boolean): Promise<ImageSetGeneration> {
    return imageSetWrite(`/api/image-sets/${round.image_set_id}/generations/${round.id}/items/${positionId}/confirm`,
      `image_sets:${round.image_set_id}:slots:${round.id}:${positionId}:confirm`,
      { expected_item_version: version, acknowledge_possible_duplicate_charge: acknowledge });
  },
  cancelImageSetGeneration(round: ImageSetGeneration): Promise<ImageSetGeneration> {
    return imageSetWrite(`/api/image-sets/${round.image_set_id}/generations/${round.id}/cancel`,
      `image_sets:${round.image_set_id}:generations:${round.id}:cancel`, { expected_generation_version: round.row_version });
  },
  imageSetGenerationAction(round: ImageSetGeneration, operation: ImageSetImageOperation,
    action: ImageSetGenerationAction, acknowledge = false, scope?: ImageSetIntentScope): Promise<ImageSetGeneration> {
    return imageSetWrite(`/api/image-sets/${round.image_set_id}/generations/${round.id}/operations/${operation.id}/${action}`,
      `image_sets:${round.image_set_id}:generations:${round.id}:${operation.id}:${action}`, {
        expected_operation_version: operation.row_version, acknowledge_possible_duplicate_charge: acknowledge, reason: "",
      }, "POST", undefined, scope);
  },
  listImageSetComposites(id: string, itemId: string, offset = 0, contextId?: string): Promise<ImageSetComposite[]> {
    return request(`/api/image-sets/${id}/items/${itemId}/composites?offset=${offset}&limit=20${contextId ? `&context_id=${contextId}` : ""}`);
  },
  getImageSetComposite(id: string, compositeId: string): Promise<ImageSetComposite> {
    return request(`/api/image-sets/${id}/composites/${compositeId}`);
  },
  setImageSetFeedback(id: string, composite: ImageSetComposite, feedback: ImageSetFeedback): Promise<ImageSetFeedbackResponse> {
    return imageSetWrite(`/api/image-sets/${id}/composites/${composite.id}/feedback`,
      `image_sets:${id}:composites:${composite.id}:feedback`, { expected_feedback_version: composite.feedback_version, feedback }, "PUT");
  },
  selectImageSetComposite(id: string, roundId: string, positionId: string, version: number, compositeId: string | null): Promise<ImageSetSelection> {
    return imageSetWrite(`/api/image-sets/${id}/generations/${roundId}/items/${positionId}/selection`,
      `image_sets:${id}:generations:${roundId}:items:${positionId}:selection`, { expected_selection_version: version, composite_id: compositeId }, "PUT");
  },
  imageSetFeedbackHistory(id: string, compositeId: string, offset = 0): Promise<ImageSetFeedbackEvent[]> {
    return request(`/api/image-sets/${id}/composites/${compositeId}/feedback-history?offset=${offset}&limit=20`);
  },
  imageSetSelectionHistory(id: string, roundId: string, positionId: string, offset = 0): Promise<ImageSetSelectionEvent[]> {
    return request(`/api/image-sets/${id}/generations/${roundId}/items/${positionId}/selection-history?offset=${offset}&limit=20`);
  },
  createImageSetRevision(id: string, compositeId: string, scope?: ImageSetIntentScope): Promise<ImageSetRevisionDraft> {
    return imageSetWrite(`/api/image-sets/${id}/composites/${compositeId}/image-revisions`,
      `image_sets:${id}:composites:${compositeId}:image-revisions`, {}, "POST", undefined, scope);
  },
  getImageSetRevision(id: string, draftId: string): Promise<ImageSetRevisionDraft> {
    return request(`/api/image-sets/${id}/image-revisions/${draftId}`);
  },
  saveImageSetRevision(draft: ImageSetRevisionDraft, input: ImageSetRevisionInput, scope?: ImageSetIntentScope): Promise<ImageSetRevisionDraft> {
    return imageSetWrite(`/api/image-sets/${draft.image_set_id}/image-revisions/${draft.id}`,
      `image_sets:${draft.image_set_id}:image-revisions:${draft.id}:update`, { prompt: input.prompt, copy: input.copy,
        selected_asset_ids: input.selected_asset_ids, natural_language_feedback: input.natural_language_feedback, expected_draft_version: draft.row_version }, "PATCH", undefined, scope);
  },
  preflightImageSetRevision(draft: ImageSetRevisionDraft, scope?: ImageSetIntentScope): Promise<ImageSetRevisionDraft> {
    return imageSetWrite(`/api/image-sets/${draft.image_set_id}/image-revisions/${draft.id}/preflight`,
      `image_sets:${draft.image_set_id}:image-revisions:${draft.id}:preflight`, { expected_draft_version: draft.row_version }, "POST", undefined, scope);
  },
  confirmImageSetRevision(draft: ImageSetRevisionDraft, acknowledge: boolean, scope?: ImageSetIntentScope): Promise<ImageSetRevisionAccepted> {
    return imageSetWrite(`/api/image-sets/${draft.image_set_id}/image-revisions/${draft.id}/confirm`,
      `image_sets:${draft.image_set_id}:image-revisions:${draft.id}:confirm`, { expected_draft_version: draft.row_version,
        input_sha256: draft.input_sha256, acknowledge_possible_duplicate_charge: acknowledge }, "POST", undefined, scope);
  },
  listImageSetRevisionPrompts(id: string, revisionId: string, offset = 0): Promise<WorkflowPromptVersion[]> {
    return request(`/api/image-sets/${id}/image-revisions/${revisionId}/prompt-versions?offset=${offset}&limit=20`);
  },
  selectImageSetRevisionPrompt(draft: ImageSetRevisionDraft, candidateId: string, scope: ImageSetIntentScope): Promise<ImageSetRevisionDraft> {
    return imageSetWrite(`/api/image-sets/${draft.image_set_id}/image-revisions/${draft.id}/prompt-selection`,
      `image_sets:${draft.image_set_id}:image-revisions:${draft.id}:prompt-selection`,
      { expected_draft_version: draft.row_version, prompt_version_id: candidateId }, "POST", undefined, scope);
  },
  editImageSetComposite(id: string, compositeId: string): Promise<ImageSetCompositionDraft> {
    return imageSetWrite(`/api/image-sets/${id}/composites/${compositeId}/edit`, `image_sets:${id}:composites:${compositeId}:edit`, {});
  },
  getImageSetComposition(id: string, draftId: string): Promise<ImageSetCompositionDraft> {
    return request(`/api/image-sets/${id}/compositions/${draftId}`);
  },
  saveImageSetComposition(draft: ImageSetCompositionDraft, input: ImageSetCompositionInput): Promise<ImageSetCompositionDraft> {
    return imageSetWrite(`/api/image-sets/${draft.image_set_id}/compositions/${draft.id}`,
      `image_sets:${draft.image_set_id}:compositions:${draft.id}:update`, { ...input, expected_draft_version: draft.row_version }, "PATCH");
  },
  preflightImageSetComposition(draft: ImageSetCompositionDraft): Promise<ImageSetCompositionDraft> {
    return imageSetWrite(`/api/image-sets/${draft.image_set_id}/compositions/${draft.id}/preflight`,
      `image_sets:${draft.image_set_id}:compositions:${draft.id}:preflight`, { expected_draft_version: draft.row_version });
  },
  confirmImageSetComposition(draft: ImageSetCompositionDraft): Promise<ImageSetCompositionAccepted> {
    return imageSetWrite(`/api/image-sets/${draft.image_set_id}/compositions/${draft.id}/confirm`,
      `image_sets:${draft.image_set_id}:compositions:${draft.id}:confirm`, {
        expected_draft_version: draft.row_version, input_sha256: draft.input_sha256, language: draft.language,
      });
  },
  async previewImageSetComposition(draft: ImageSetCompositionDraft, input: ImageSetCompositionInput, signal?: AbortSignal): Promise<Blob> {
    const response = await fetch(toApiUrl(`/api/image-sets/${draft.image_set_id}/compositions/${draft.id}/preview`), {
      method: "POST", credentials: "include", signal, headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...input, expected_draft_version: draft.row_version }),
    });
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null);
      throw new ApiError(response.status, body && typeof body === "object" && "detail" in body ? body.detail : "排版预览失败");
    }
    if (!response.headers.get("Content-Type")?.startsWith("image/png")) throw new ApiError(502, "排版预览返回无效图片");
    return response.blob();
  },
  getCompositionTemplates(): Promise<{ items: CompositionTemplate[] }> { return request("/api/composition-templates"); },
  prepareMask(task: PrototypeTask, itemId: string, input: MaskInput): Promise<MaskAsset> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/items/${itemId}/masks`, `mask:${itemId}:prepare`, { ...input, expected_row_version: task.row_version });
  },
  confirmMask(task: PrototypeTask, mask: MaskAsset): Promise<ExecutionSummary> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/items/${mask.item_id}/masks/${mask.id}/confirm`, `mask:${mask.id}:confirm`, { expected_row_version: task.row_version, input_sha256: mask.input_sha256 });
  },
  getCompositionCreationRecovery(taskId: string, itemId: string): ApiError | null {
    return retainedSubmissionRecovery(`/api/prototype-tasks/${taskId}/items/${itemId}/composition-drafts`, `composition:${itemId}:create`);
  },
  createCompositionDraft(task: PrototypeTask, itemId: string, input: CompositionDraftInput): Promise<CompositionDraft> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/items/${itemId}/composition-drafts`, `composition:${itemId}:create`, { ...input, expected_row_version: task.row_version });
  },
  saveCompositionDraft(draft: CompositionDraft, copy: CopyPayloadV2, parameters: CompositionParameters): Promise<CompositionDraft> {
    return controlledWrite(`/api/prototype-tasks/${draft.task_id}/items/${draft.item_id}/composition-drafts/${draft.id}`, `composition:${draft.id}:update`, { expected_row_version: draft.row_version, copy_payload: copy, parameters }, "PATCH");
  },
  preflightComposition(draft: CompositionDraft): Promise<CompositionDraft> {
    return controlledWrite(`/api/prototype-tasks/${draft.task_id}/items/${draft.item_id}/composition-drafts/${draft.id}/preflight`, `composition:${draft.id}:preflight`, { expected_row_version: draft.row_version });
  },
  confirmComposition(task: PrototypeTask, draft: CompositionDraft): Promise<ExecutionSummary> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/items/${draft.item_id}/composition-drafts/${draft.id}/confirm`, `composition:${draft.id}:confirm`, {
      expected_row_version: task.row_version, expected_draft_row_version: draft.row_version,
      content_language: draft.content_language, input_sha256: draft.preflight?.input_sha256,
    });
  },
  getPrototypeExperiments(productId: string): Promise<{ items: PrototypeExperiment[] }> {
    return request(`/api/prototype-experiments?product_id=${encodeURIComponent(productId)}`);
  },
  getPrototypeTasks(productId: string): Promise<{ items: PrototypeStatus[]; next_cursor: string | null }> {
    return request(`/api/products/${productId}/prototype-tasks`);
  },
  getPrototypeTask(taskId: string): Promise<PrototypeTask> { return request(`/api/prototype-tasks/${taskId}`); },
  getPrototypeStatus(taskId: string): Promise<PrototypeStatus> { return request(`/api/prototype-tasks/${taskId}/status`); },
  getPrototypeCreationRecovery(productId: string): ApiError | null {
    return retainedSubmissionRecovery(`/api/products/${productId}/prototype-tasks`, `product:${productId}:create-prototype`);
  },
  createPrototype(productId: string, experimentId: string, draft: PrototypeDraft): Promise<PrototypeTask> {
    return controlledWrite(`/api/products/${productId}/prototype-tasks`, `product:${productId}:create-prototype`, { ...draft, experiment_run_id: experimentId });
  },
  savePrototypeDraft(task: PrototypeTask, draft: PrototypeDraft): Promise<PrototypeTask> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/draft`, `prototype:${task.id}:draft`, { ...draft, expected_row_version: task.row_version }, "PATCH");
  },
  preparePrototypeText(task: PrototypeTask): Promise<ExecutionSummary> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/text-preparations`, `prototype:${task.id}:text-preparations`, { expected_row_version: task.row_version, content_language: task.draft_content_language });
  },
  confirmPrototype(task: PrototypeTask, plan: PrototypePlan): Promise<PrototypeTask> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/confirm`, `prototype:${task.id}:confirm`, { expected_row_version: task.row_version, plan_id: plan.id, plan_sha256: plan.input_sha256, preview_revision: plan.preview_revision, content_language: plan.content_language });
  },
  generatePrototype(task: PrototypeTask, plan: PrototypePlan): Promise<{ operation_ids: string[] }> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/generate`, `prototype:${task.id}:generate`, { expected_row_version: task.row_version, accepted_plan_id: plan.id });
  },
  cancelPrototype(task: PrototypeTask): Promise<PrototypeTask> {
    return controlledWrite(`/api/prototype-tasks/${task.id}/cancel`, `prototype:${task.id}:cancel`, { expected_row_version: task.row_version });
  },
  executeAction(operation: ExecutionSummary, action: ExecutionAction, acknowledge: boolean): Promise<unknown> {
    const retryLegacy = action === "retry" && operation.source_kind !== "prototype";
    const scope = retryLegacy ? `${operation.source_kind === "image_session" ? "image_task" : "workflow_run"}:${operation.retry_url.split("/").at(-2)}:retry` : `operation:${operation.operation_id}:${action}`;
    return controlledWrite(action === "retry" ? operation.retry_url : `${operation.action_url}/${action}`, scope, {
      expected_row_version: retryLegacy ? operation.root_row_version : operation.row_version,
      acknowledge_possible_duplicate_charge: acknowledge,
    });
  },
  getSessionState(): Promise<SessionState> {
    return request<SessionState>("/api/auth/session");
  },
  createSession(adminKey: string): Promise<{ ok: boolean }> {
    return request("/api/auth/session", {
      method: "POST",
      body: JSON.stringify({ admin_key: adminKey }),
    });
  },
  destroySession(): Promise<{ ok: boolean }> {
    return request("/api/auth/session", { method: "DELETE" });
  },
  listProducts(input?: { page?: number; page_size?: number }): Promise<ProductListResponse> {
    const page = input?.page ?? 1;
    const pageSize = input?.page_size ?? 20;
    return request(`/api/products?page=${encodeURIComponent(page)}&page_size=${encodeURIComponent(pageSize)}`);
  },
  getProduct(productId: string): Promise<ProductDetail> {
    return request(`/api/products/${productId}`);
  },
  deleteProduct(productId: string): Promise<void> {
    return request(`/api/products/${productId}`, { method: "DELETE" });
  },
  getProductHistory(productId: string): Promise<ProductHistory> {
    return request(`/api/products/${productId}/history`);
  },
  getConfig(): Promise<ConfigResponse> {
    return request("/api/settings");
  },
  getProviderConfig(): Promise<ProviderConfigResponse> {
    return request("/api/settings/provider-config");
  },
  createProviderProfile(payload: ProviderProfileCreateRequest): Promise<ProviderProfile> {
    return request("/api/settings/provider-profiles", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateProviderProfile(profileId: string, payload: ProviderProfileUpdateRequest): Promise<ProviderProfile> {
    return request(`/api/settings/provider-profiles/${profileId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  archiveProviderProfile(profileId: string): Promise<ProviderProfile> {
    return request(`/api/settings/provider-profiles/${profileId}`, { method: "DELETE" });
  },
  updateProviderBinding(purpose: "text" | "image", payload: ProviderBindingUpdateRequest): Promise<ProviderBinding> {
    return request(`/api/settings/provider-bindings/${purpose}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  getSettingsLockState(): Promise<SettingsLockState> {
    return request("/api/settings/lock-state");
  },
  getRuntimeConfig(): Promise<RuntimeConfig> {
    return request("/api/settings/runtime");
  },
  getGenerationQueueOverview(): Promise<GenerationQueueOverview> {
    return request("/api/generation-queue");
  },
  unlockSettings(token: string): Promise<SettingsLockState> {
    return request("/api/settings/unlock", {
      method: "POST",
      body: JSON.stringify({ token }),
    });
  },
  updateConfig(payload: ConfigUpdateRequest): Promise<ConfigResponse> {
    return request("/api/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  exportSettings(): Promise<SettingsExportPayload> {
    return request("/api/settings/export");
  },
  previewSettingsImport(payload: SettingsExportPayload): Promise<SettingsImportPreviewResponse> {
    return request("/api/settings/import/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  importSettings(payload: SettingsExportPayload): Promise<SettingsImportCommitResponse> {
    return request("/api/settings/import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  async createProduct(input: CreateProductInput): Promise<ProductDetail> {
    const formData = new FormData();
    formData.set("name", input.name);
    formData.set("image", input.file);
    input.referenceFiles?.forEach((referenceFile) => {
      formData.append("reference_images", referenceFile);
    });
    if (input.category) {
      formData.set("category", input.category);
    }
    if (input.price) {
      formData.set("price", input.price);
    }
    if (input.source_note) {
      formData.set("source_note", input.source_note);
    }
    if (input.canvas_template_key !== undefined) {
      formData.set("canvas_template_key", input.canvas_template_key);
    }
    if (input.template_language !== undefined) {
      formData.set("template_language", input.template_language);
    }
    return request("/api/products", {
      method: "POST",
      body: formData,
    });
  },
  async addReferenceImages(productId: string, files: File[]): Promise<ProductDetail> {
    const formData = new FormData();
    files.forEach((file) => {
      formData.append("reference_images", file);
    });
    return request(`/api/products/${productId}/reference-images`, {
      method: "POST",
      body: formData,
    });
  },
  listImageSessions(): Promise<ImageSessionListResponse> {
    return request("/api/image-sessions");
  },
  createImageSession(input: { title?: string }): Promise<ImageSessionDetail> {
    return request("/api/image-sessions", {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  getImageSession(sessionId: string): Promise<ImageSessionDetail> {
    return request(`/api/image-sessions/${sessionId}`);
  },
  getImageSessionStatus(sessionId: string): Promise<ImageSessionStatus> {
    return request(`/api/image-sessions/${sessionId}/status`);
  },
  updateImageSession(sessionId: string, input: { title: string }): Promise<ImageSessionDetail> {
    return request(`/api/image-sessions/${sessionId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
    });
  },
  deleteImageSession(sessionId: string): Promise<void> {
    return request(`/api/image-sessions/${sessionId}`, { method: "DELETE" });
  },
  async addImageSessionReferenceImages(sessionId: string, files: File[]): Promise<ImageSessionDetail> {
    const formData = new FormData();
    files.forEach((file) => {
      formData.append("reference_images", file);
    });
    return request(`/api/image-sessions/${sessionId}/reference-images`, {
      method: "POST",
      body: formData,
    });
  },
  deleteImageSessionReferenceImage(sessionId: string, assetId: string): Promise<ImageSessionDetail> {
    return request(`/api/image-sessions/${sessionId}/reference-images/${assetId}`, { method: "DELETE" });
  },
  generateImageSessionRound(
    sessionId: string,
    input: {
      prompt: string;
      size: string;
      base_asset_id?: string | null;
      selected_reference_asset_ids?: string[];
      generation_count?: number;
      tool_options?: ImageToolOptions | null;
    },
  ): Promise<ImageSessionDetail> {
    return controlledWrite(`/api/image-sessions/${sessionId}/generate`, `image_session:${sessionId}:generate`, input);
  },
  retryImageSessionGenerationTask(sessionId: string, taskId: string, expectedVersion?: number): Promise<ImageSessionDetail> {
    return controlledWrite(`/api/image-sessions/${sessionId}/generation-tasks/${taskId}/retry`, `image_task:${taskId}:retry`, { expected_row_version: expectedVersion });
  },
  cancelImageSessionGenerationTask(sessionId: string, taskId: string, expectedVersion?: number): Promise<ImageSessionDetail> {
    return controlledWrite(`/api/image-sessions/${sessionId}/generation-tasks/${taskId}/cancel`, `image_task:${taskId}:cancel`, { expected_row_version: expectedVersion });
  },
  attachImageSessionAssetToProduct(
    sessionId: string,
    assetId: string,
    input: { product_id: string; target: "reference" | "main_source" },
  ): Promise<ProductWritebackResponse> {
    return request(`/api/image-sessions/${sessionId}/assets/${assetId}/attach-to-product`, {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  listGalleryEntries(filters?: GalleryFilters, signal?: AbortSignal): Promise<GalleryEntryListResponse> {
    const params = new URLSearchParams();
    if (filters?.start_date) params.set("start_date", filters.start_date);
    if (filters?.end_date) params.set("end_date", filters.end_date);
    if (filters?.sku_query?.trim()) params.set("sku_query", filters.sku_query.trim());
    return request(`/api/gallery${params.size ? `?${params}` : ""}`, { signal });
  },
  listGallerySkus(signal?: AbortSignal): Promise<{ items: GallerySkuOption[] }> {
    return request("/api/gallery/skus", { signal });
  },
  updateGallerySku(input: UpdateGallerySkuInput): Promise<GalleryEntryListResponse> {
    return request("/api/gallery/sku", { method: "PATCH", body: JSON.stringify(input) });
  },
  saveGalleryEntry(imageSessionAssetId: string): Promise<GalleryEntry> {
    return request("/api/gallery", {
      method: "POST",
      body: JSON.stringify({ image_session_asset_id: imageSessionAssetId }),
    });
  },
  getProductWorkflow(productId: string): Promise<ProductWorkflow> {
    return request(`/api/products/${productId}/workflow`);
  },
  getProductWorkflowStatus(productId: string): Promise<ProductWorkflowStatus> {
    return request(`/api/products/${productId}/workflow/status`);
  },
  listCanvasTemplates(): Promise<CanvasTemplateListResponse> {
    return request("/api/workflow/canvas-templates");
  },
  applyWorkflowTemplateGroup(productId: string, input: ApplyWorkflowTemplateGroupInput): Promise<ProductWorkflow> {
    return request(`/api/products/${productId}/workflow/template-groups`, {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  duplicateWorkflowNodeGroup(
    productId: string,
    input: DuplicateWorkflowNodeGroupInput,
  ): Promise<ProductWorkflow> {
    return request(`/api/products/${productId}/workflow/node-groups/duplicate`, {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  createUserTemplateGroup(productId: string, input: CreateUserTemplateGroupInput): Promise<CanvasTemplateSummary> {
    return request(`/api/products/${productId}/workflow/user-template-groups`, {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  updateUserTemplateGroup(templateId: string, input: UpdateUserTemplateGroupInput): Promise<CanvasTemplateSummary> {
    return request(`/api/workflow/user-template-groups/${templateId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
    });
  },
  archiveUserTemplateGroup(templateId: string): Promise<void> {
    return request(`/api/workflow/user-template-groups/${templateId}`, {
      method: "DELETE",
    });
  },
  createWorkflowNode(
    productId: string,
    input: {
      node_type: ProductWorkflow["nodes"][number]["node_type"];
      title: string;
      position_x: number;
      position_y: number;
      config_json: Record<string, unknown>;
    },
  ): Promise<ProductWorkflow> {
    return request(`/api/products/${productId}/workflow/nodes`, {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  updateWorkflowNode(
    nodeId: string,
    input: {
      title?: string;
      position_x?: number;
      position_y?: number;
      config_json?: Record<string, unknown>;
    },
  ): Promise<ProductWorkflow> {
    return request(`/api/workflow-nodes/${nodeId}`, {
      method: "PATCH",
      body: JSON.stringify(input),
    });
  },
  updateWorkflowNodeCopy(nodeId: string, payload: CopySetUpdateRequest): Promise<ProductWorkflow> {
    return request(`/api/workflow-nodes/${nodeId}/copy`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  async uploadWorkflowNodeImage(
    nodeId: string,
    input: { file: File; role?: string; label?: string },
  ): Promise<ProductWorkflow> {
    const formData = new FormData();
    formData.set("image", input.file);
    if (input.role) {
      formData.set("role", input.role);
    }
    if (input.label) {
      formData.set("label", input.label);
    }
    return request(`/api/workflow-nodes/${nodeId}/image`, {
      method: "POST",
      body: formData,
    });
  },
  bindWorkflowNodeImage(
    nodeId: string,
    input: { source_asset_id?: string; poster_variant_id?: string },
  ): Promise<ProductWorkflow> {
    return request(`/api/workflow-nodes/${nodeId}/image-source`, {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  createWorkflowEdge(
    productId: string,
    input: { source_node_id: string; target_node_id: string; source_handle?: string; target_handle?: string },
  ): Promise<ProductWorkflow> {
    return request(`/api/products/${productId}/workflow/edges`, {
      method: "POST",
      body: JSON.stringify(input),
    });
  },
  deleteWorkflowEdge(edgeId: string): Promise<ProductWorkflow> {
    return request(`/api/workflow-edges/${edgeId}`, { method: "DELETE" });
  },
  deleteWorkflowNode(nodeId: string): Promise<ProductWorkflow> {
    return request(`/api/workflow-nodes/${nodeId}`, { method: "DELETE" });
  },
  runProductWorkflow(productId: string, input?: { start_node_id?: string }): Promise<ProductWorkflow> {
    return controlledWrite(`/api/products/${productId}/workflow/run`, `product:${productId}:run`, input ?? {});
  },
  cancelProductWorkflowRun(productId: string, runId: string, expectedVersion?: number): Promise<ProductWorkflow> {
    return controlledWrite(`/api/products/${productId}/workflow/runs/${runId}/cancel`, `workflow_run:${runId}:cancel`, { expected_row_version: expectedVersion });
  },
  retryProductWorkflowRun(productId: string, runId: string, expectedVersion?: number): Promise<ProductWorkflow> {
    return controlledWrite(`/api/products/${productId}/workflow/runs/${runId}/retry`, `workflow_run:${runId}:retry`, { expected_row_version: expectedVersion });
  },
};
