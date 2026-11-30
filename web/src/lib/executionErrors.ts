import { ApiError } from "./api";
import type { TranslateFunction } from "./preferences";

const compositionCodes = ["font_missing", "font_hash_mismatch", "font_invalid", "missing_glyph", "unsupported_text_layout",
    "text_overflow", "invalid_layout", "invalid_canvas", "base_unavailable", "render_config_mismatch",
    "composition_text_limit", "printable_text_required", "composition_confirmation_stale", "composition_preflight_stale",
    "composition_storage_unavailable", "composition_receipt_invalid", "composition_receipt_mismatch", "composition_file_limit"] as const;

export function executionErrorMessage(error: unknown, t: TranslateFunction): string {
  const message = error instanceof Error ? error.message : "";
  const compositionCode = compositionCodes.find((code) => message.includes(code));
  if (compositionCode) return t(`composition.error.${compositionCode}`);
  if (message.includes("mask_")) return t("mask.error");
  if (message.includes("composition_templates_unavailable")) return t("composition.templatesFailed");
  if (message.includes("previous_submission_recovered")) return "上次提交已恢复；当前修改仍保留，请确认后再次提交。";
  if (message.includes("submission_closed")) return t("execution.intentResolved");
  if (message.includes("row_version_conflict")) return t("execution.errorConflict");
  if (message.includes("composition_source_not_terminal") || message.includes("slot_already_active")) return t("execution.errorAction");
  if (message.includes("submission_unresolved") || message.includes("commit_outcome") || message.includes("retry_same")) return t("execution.errorUncertain");
  if (message.includes("quota")) return t("execution.errorQuota");
  if (message.includes("verification_") || message.includes("real_provider")) return t("execution.errorIsolation");
  if (error instanceof ApiError) {
    if (error.status === 401 || error.status === 403) return t("execution.errorPermission");
    if (error.status === 422) return t("execution.errorInput");
    if (error.status === 409) return t("execution.errorAction");
  }
  return t("execution.errorNetwork");
}
