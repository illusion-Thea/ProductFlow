import type { ImageSetPlanEntry, ImageSetPlanPosition, ImageSetPlanSection } from "./types";
import { isOverlayLayout } from "./imageSetGenerationContracts";

const fields = ["purpose", "copy", "prompt"] as const;
// Legacy references remain readable; current plans cite the complete free-text documents.
const infoFields = ["name", "audience", "sellingPoints", "profile", "craft", "experience", "styling",
  "product_info_text", "user_supplementary_input"];
const record = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every((item) => typeof item === "string");

export function isPlanPosition(value: unknown): value is ImageSetPlanPosition {
  return record(value) && typeof value.kind === "string" && ["selling", "scene", "white", "detail"].includes(value.kind)
    && typeof value.number === "number" && Number.isInteger(value.number) && value.number >= 1 && value.number <= 10;
}

export function isPlanSection(value: unknown): value is ImageSetPlanSection {
  return record(value) && typeof value.text === "string" && strings(value.unknowns) && Array.isArray(value.sources)
    && value.sources.every((source) => record(source) && typeof source.kind === "string"
      && ["user_input", "visible_image", "ai_suggestion", "unknown"].includes(source.kind)
      && typeof source.explanation === "string" && strings(source.asset_ids) && strings(source.info_fields)
      && source.info_fields.every((field) => infoFields.includes(field)) && Array.isArray(source.plan_fields)
      && source.plan_fields.every((reference) => record(reference) && isPlanPosition(reference)
        && typeof reference.field === "string" && (fields as readonly string[]).includes(reference.field)));
}

export function isPlanEntry(value: unknown): value is ImageSetPlanEntry {
  if (!record(value) || !isPlanPosition(value)) return false;
  if (value.layout != null && !isOverlayLayout(value.layout)) return false;
  return fields.every((field) => {
    const section = value[field];
    return record(section) && isPlanSection(section) && typeof section.user_locked === "boolean"
      && typeof section.origin === "string" && ["empty", "manual", "ai"].includes(section.origin);
  });
}
