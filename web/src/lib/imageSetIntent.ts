import { executionPayloadHash, type IntentStorage } from "./executionIntent";
import { isPlanEntry } from "./imageSetPlanContracts";
import { generationWriteResponse } from "./imageSetGenerationContracts";
import { isImageSetExports } from "./imageSetExportContracts";
import { workflowWriteResponse } from "./imageSetWorkflowContracts";
import { isReferenceGenerationReceipt } from "./imageSetReferenceGeneration";
import { imageSetIntentScope, imageSetScopesConflict, isImageSetIntentScope, type ImageSetIntentScope } from "./imageSetIntentScope";

export interface ImageSetIntent {
  key: string; route: string; environment: string; payloadHash: string;
  scope?: ImageSetIntentScope;
  expected?: { draftId?: string; minimumVersion?: number; originalSha256?: string; sourceRootVersion?: number;
    operationDraftId?: string; acceptedDraftVersion?: number; acceptedRevisionVersion?: number; confirmedPromptVersionId?: string;
    generationDraftId?: string; generationPromptId?: string; preflightSha256?: string;
    revisionVersion?: number; revisionPromptId?: string; revisionInputSha256?: string };
}
export const imageSetIntentKey = "productflow.image-set.pending";
export const imageSetIntentsKey = "productflow.image-set.pending.v2";
export const imageSetIntentsChanged = "productflow-image-set-intents-changed";

function parseIntent(raw: string): ImageSetIntent {
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || !["key", "route", "environment", "payloadHash"].every(
    (key) => key in value && typeof (value as Record<string, unknown>)[key] === "string",
  )) throw new Error("套图提交记录不可用，请保留当前草稿并联系管理员核验。");
  if ("scope" in value && (!isImageSetIntentScope(value.scope)
    || value.scope.rootId !== String((value as Record<string, unknown>).route).split(":")[1])) {
    throw new Error("套图提交范围不可用，请保留原记录并核验。");
  }
  if ("scope" in value && isImageSetIntentScope(value.scope)) {
    const derived = imageSetIntentScope(String((value as Record<string, unknown>).route), value.scope);
    if (derived.group !== value.scope.group) throw new Error("套图提交范围不可用，请保留原记录并核验。");
  }
  if ("expected" in value) {
    const expected = value.expected;
    if (!expected || typeof expected !== "object" || Array.isArray(expected) || !Object.entries(expected).every(([key, entry]) => {
      if (["draftId", "operationDraftId", "confirmedPromptVersionId", "generationDraftId", "generationPromptId", "revisionPromptId"].includes(key)) return typeof entry === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(entry);
      if (["originalSha256", "preflightSha256", "revisionInputSha256"].includes(key)) return typeof entry === "string" && /^[a-f0-9]{64}$/.test(entry);
      return ["minimumVersion", "sourceRootVersion", "acceptedDraftVersion", "acceptedRevisionVersion", "revisionVersion"].includes(key)
        && typeof entry === "number" && Number.isSafeInteger(entry) && entry > 0;
    })) throw new Error("套图提交记录不可用，请保留当前草稿并联系管理员核验。");
  }
  return value as ImageSetIntent;
}

export function readImageSetIntents(storage: IntentStorage): ImageSetIntent[] {
  const legacy = storage.getItem(imageSetIntentKey);
  const raw = storage.getItem(imageSetIntentsKey);
  const rows: unknown = raw ? JSON.parse(raw) : [];
  if (!Array.isArray(rows)) throw new Error("套图提交记录不可用，请保留当前草稿并联系管理员核验。");
  const values = rows.map((row) => parseIntent(JSON.stringify(row)));
  if (values.some((v) => !v.scope) || new Set(values.map((v) => v.key)).size !== values.length) {
    throw new Error("套图提交记录不可用，请保留当前草稿并联系管理员核验。");
  }
  return legacy ? [parseIntent(legacy), ...values] : values;
}

export function readImageSetIntent(storage: IntentStorage, key?: string): ImageSetIntent | null {
  const rows = readImageSetIntents(storage);
  return (key ? rows.find((row) => row.key === key) : rows[0]) ?? null;
}

function changed() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(imageSetIntentsChanged));
}

export async function beginImageSetIntent(storage: IntentStorage, environment: string, route: string, payload: unknown,
  hint?: ImageSetIntentScope) {
  const scope = imageSetIntentScope(route, hint);
  const blocked = () => readImageSetIntents(storage).some((row) => row.environment === environment
    && (!row.scope || imageSetScopesConflict(scope, row.scope)));
  if (blocked()) throw new Error("上次套图提交尚未核验，请先核验提交结果。");
  const payloadHash = await executionPayloadHash(payload);
  // Hashing yields; a second click may have reserved an intent in the meantime.
  if (blocked()) throw new Error("上次套图提交尚未核验，请先核验提交结果。");
  const intent: ImageSetIntent = { key: crypto.randomUUID(), environment, route, payloadHash, scope };
  if (payload && typeof payload === "object") {
    const data = payload as Record<string, unknown>;
    if ((route.endsWith(":analyses") && route.includes(":workflow:") || route.endsWith(":prompt-rewrites"))
      && typeof data.expected_draft_id === "string" && typeof data.expected_draft_version === "number") {
      intent.expected = { operationDraftId: data.expected_draft_id, acceptedDraftVersion: data.expected_draft_version,
        ...(typeof data.expected_revision_version === "number" ? { acceptedRevisionVersion: data.expected_revision_version } : {}) };
    } else if (route.includes(":workflow:") && typeof data.expected_draft_id === "string" && typeof data.expected_row_version === "number") {
      intent.expected = route.endsWith(":generate") ? { generationDraftId: data.expected_draft_id,
        acceptedDraftVersion: data.expected_row_version, generationPromptId: String(data.prompt_version_id), preflightSha256: String(data.preflight_sha256) }
        : { draftId: data.expected_draft_id, minimumVersion: data.expected_row_version };
      if (route.endsWith(":plan-confirmations") && typeof data.prompt_version_id === "string") {
        intent.expected.confirmedPromptVersionId = data.prompt_version_id;
      }
    } else if (scope.contextId && route.split(":")[2] === "image-revisions" && typeof data.expected_draft_version === "number") {
      intent.expected = { revisionVersion: data.expected_draft_version + (route.endsWith(":preflight") ? 0 : 1),
        ...(typeof data.prompt_version_id === "string" ? { revisionPromptId: data.prompt_version_id } : {}),
        ...(typeof data.input_sha256 === "string" ? { revisionInputSha256: data.input_sha256 } : {}) };
    } else if (route.endsWith(":workflow-contexts") && typeof data.expected_row_version === "number") {
      intent.expected = { sourceRootVersion: data.expected_row_version };
    } else if (route.endsWith(":reference-assets") && data.image && typeof data.image === "object" && "sha256" in data.image
      && typeof data.image.sha256 === "string") intent.expected = { originalSha256: data.image.sha256 };
  }
  const rows = JSON.parse(storage.getItem(imageSetIntentsKey) ?? "[]") as ImageSetIntent[];
  storage.setItem(imageSetIntentsKey, JSON.stringify([...rows, intent]));
  changed();
  return intent;
}

export function isImageSetWriteResponse(value: unknown, route?: string, environment?: string): boolean {
  const scope = route?.split(":");
  if (scope?.length === 6 && scope[2] === "workflow" && scope[5] === "generate") {
    return isReferenceGenerationReceipt(value, scope[1], scope[3], scope[4], environment);
  }
  const workflow = route ? workflowWriteResponse(value, route, environment) : null;
  if (workflow !== null) return workflow;
  const parts = route?.split(":");
  if (parts?.length === 5 && parts[2] === "composites" && parts[4] === "exports") {
    return isImageSetExports(value, parts[1], parts[3]);
  }
  const generationResponse = route ? generationWriteResponse(value, route) : null;
  if (generationResponse !== null) return generationResponse;
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  if (route?.endsWith(":plans") || route?.endsWith(":plan-selection") || "image_set_id" in item) {
    if (typeof item.image_set_id !== "string" || typeof item.row_version !== "number" || !Number.isInteger(item.row_version)
      || item.row_version < 1 || typeof item.language !== "string" || !["zh", "ms", "id", "fil"].includes(item.language)
      || typeof item.stale !== "boolean" || typeof item.current_input_hash !== "string") return false;
    if (item.version === null) return true;
    if (!item.version || typeof item.version !== "object") return false;
    const version = item.version as Record<string, unknown>;
    if (typeof version.id !== "string" || version.language !== item.language || !version.document || typeof version.document !== "object") return false;
    const document = version.document as Record<string, unknown>;
    return document.language === item.language && Array.isArray(document.items) && document.items.every(isPlanEntry)
      && (document.render_mode === "native" ? typeof document.style_brief === "string" && document.style_brief.trim().length > 0
        : document.render_mode === undefined || document.render_mode === "local_overlay");
  }
  if (typeof item.id === "string" && typeof item.row_version === "number" && Number.isInteger(item.row_version)
      && item.row_version > 0 && item.draft && Array.isArray(item.assets)) return true;
  if (typeof item.operation_id !== "string" || !item.status || typeof item.status !== "object") return false;
  const status = item.status as Record<string, unknown>;
  return typeof status.id === "string" && Number.isInteger(status.row_version) && typeof status.row_version === "number"
    && status.row_version > 0 && typeof status.has_uncertain_request === "boolean";
}

export function clearImageSetIntent(storage: IntentStorage, key: string) {
  readImageSetIntents(storage); // Validate all retained records before mutating either format.
  const legacy = storage.getItem(imageSetIntentKey);
  if (legacy && parseIntent(legacy).key === key) storage.removeItem(imageSetIntentKey);
  const rows = JSON.parse(storage.getItem(imageSetIntentsKey) ?? "[]") as ImageSetIntent[];
  storage.setItem(imageSetIntentsKey, JSON.stringify(rows.filter((row) => row.key !== key)));
  changed();
}

export function isImageSetIntentResponse(value: unknown, intent: ImageSetIntent): boolean {
  if (!isImageSetWriteResponse(value, intent.route, intent.environment)) return false;
  const data = value as Record<string, unknown>;
  if (intent.scope && ((data.context_id !== undefined && intent.scope.contextId !== undefined && data.context_id !== intent.scope.contextId)
    || (data.item_id !== undefined && intent.scope.itemId !== undefined && data.item_id !== intent.scope.itemId))) return false;
  if (intent.scope?.group === "review" && (!data.operation || typeof data.operation !== "object"
    || !("composite_id" in data.operation) || data.operation.composite_id !== intent.scope.resourceId)) return false;
  if (!intent.expected) return true;
  const expected = intent.expected;
  if (expected.revisionVersion !== undefined) {
    const revision = data.draft && typeof data.draft === "object" ? data.draft as Record<string, unknown> : data;
    // A save that changed nothing preserves the draft version, selection and preflight.
    const unchanged = intent.route.split(":")[2] === "image-revisions" && intent.route.endsWith(":update")
      && revision.row_version === expected.revisionVersion - 1;
    if ((!unchanged && revision.row_version !== expected.revisionVersion) || revision.context_id !== intent.scope?.contextId
      || revision.item_id !== intent.scope?.itemId
      || expected.revisionPromptId !== undefined && revision.selected_prompt_version_id !== expected.revisionPromptId
      || expected.revisionInputSha256 !== undefined && revision.input_sha256 !== expected.revisionInputSha256) return false;
  }
  return (expected.draftId === undefined || data.id === expected.draftId)
    && (expected.generationDraftId === undefined || data.draft_id === expected.generationDraftId)
    && (expected.generationPromptId === undefined || data.prompt_version_id === expected.generationPromptId)
    && (expected.preflightSha256 === undefined || data.input_sha256 === expected.preflightSha256)
    && (expected.confirmedPromptVersionId === undefined || data.confirmed_prompt_version_id === expected.confirmedPromptVersionId)
    && (expected.operationDraftId === undefined || Boolean(data.operation && typeof data.operation === "object"
      && "slot_draft_id" in data.operation && data.operation.slot_draft_id === expected.operationDraftId))
    && (expected.acceptedDraftVersion === undefined || data.accepted_draft_version === expected.acceptedDraftVersion)
    && (expected.acceptedRevisionVersion === undefined || data.accepted_revision_version === expected.acceptedRevisionVersion)
    && (expected.minimumVersion === undefined || typeof data.row_version === "number" && data.row_version >= expected.minimumVersion)
    && (expected.originalSha256 === undefined || data.original_sha256 === expected.originalSha256)
    && (expected.sourceRootVersion === undefined || (data.accepted_root_version !== undefined
      ? data.accepted_root_version === expected.sourceRootVersion
      : Boolean(data.snapshot && typeof data.snapshot === "object"
        && "source_root_version" in data.snapshot && data.snapshot.source_root_version === expected.sourceRootVersion)));
}
