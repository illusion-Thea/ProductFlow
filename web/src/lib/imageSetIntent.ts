import { executionPayloadHash, type IntentStorage } from "./executionIntent";
import { isPlanEntry } from "./imageSetPlanContracts";
import { generationWriteResponse } from "./imageSetGenerationContracts";
import { isImageSetExports } from "./imageSetExportContracts";

export interface ImageSetIntent {
  key: string; route: string; environment: string; payloadHash: string;
}
export const imageSetIntentKey = "productflow.image-set.pending";

export function readImageSetIntent(storage: IntentStorage): ImageSetIntent | null {
  const raw = storage.getItem(imageSetIntentKey);
  if (!raw) return null;
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || !["key", "route", "environment", "payloadHash"].every(
    (key) => key in value && typeof (value as Record<string, unknown>)[key] === "string",
  )) throw new Error("套图提交记录不可用，请保留当前草稿并联系管理员核验。");
  return value as ImageSetIntent;
}

export async function beginImageSetIntent(storage: IntentStorage, environment: string, route: string, payload: unknown) {
  if (readImageSetIntent(storage)) throw new Error("上次套图提交尚未核验，请先核验提交结果。");
  const payloadHash = await executionPayloadHash(payload);
  // Hashing yields; a second click may have reserved an intent in the meantime.
  if (readImageSetIntent(storage)) throw new Error("上次套图提交尚未核验，请先核验提交结果。");
  const intent: ImageSetIntent = { key: crypto.randomUUID(), environment, route, payloadHash };
  storage.setItem(imageSetIntentKey, JSON.stringify(intent));
  return intent;
}

export function isImageSetWriteResponse(value: unknown, route?: string): boolean {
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
  if (readImageSetIntent(storage)?.key === key) storage.removeItem(imageSetIntentKey);
}
