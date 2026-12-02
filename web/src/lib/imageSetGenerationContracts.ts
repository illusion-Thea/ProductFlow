import type { ImageSetCompositionDraft, ImageSetGeneration, ImageSetOverlayLayout } from "./imageSetGenerationTypes";

const object = (v: unknown): v is Record<string, unknown> => Boolean(v && typeof v === "object" && !Array.isArray(v));
const integer = (v: unknown, min: number, max: number) => typeof v === "number" && Number.isInteger(v) && v >= min && v <= max;
export function isOverlayLayout(v: unknown): v is ImageSetOverlayLayout {
  return object(v) && integer(v.x, 0, 8192) && integer(v.y, 0, 8192) && integer(v.box_width, 1, 8192)
    && integer(v.box_height, 1, 8192) && integer(v.font_size, 8, 256) && integer(v.line_spacing, 0, 128)
    && ["left", "center", "right"].includes(String(v.align)) && typeof v.negative_space === "string"
    && [v.text_color, v.background_color].every((c) => typeof c === "string" && /^#[0-9a-fA-F]{6}$/.test(c));
}
const language = (v: unknown) => typeof v === "string" && ["zh", "ms", "id", "fil"].includes(v);
function isComposite(v: unknown): boolean {
  return object(v) && ["id", "item_id", "generation_id", "generation_item_id", "copy", "sha256", "preview_url", "download_url"].every(
    (key) => typeof v[key] === "string") && language(v.language) && isOverlayLayout(v.layout)
    && integer(v.version_no, 1, Number.MAX_SAFE_INTEGER) && integer(v.width, 1, 8192) && integer(v.height, 1, 8192)
    && typeof v.is_late === "boolean" && v.feedback === "undecided";
}
export function isGeneration(v: unknown): v is ImageSetGeneration {
  return object(v) && typeof v.id === "string" && typeof v.image_set_id === "string" && language(v.language)
    && typeof v.plan_version_id === "string" && integer(v.row_version, 1, Number.MAX_SAFE_INTEGER)
    && integer(v.status_version, 1, Number.MAX_SAFE_INTEGER) && ["active", "finished", "cancelled"].includes(String(v.state))
    && typeof v.cancel_requested === "boolean" && Array.isArray(v.items) && v.items.length > 0 && v.items.every((item) =>
      object(item) && typeof item.id === "string" && typeof item.item_id === "string" && isOverlayLayout(item.layout)
      && ["purpose", "copy", "prompt"].every((key) => typeof item[key] === "string")
      && integer(item.width, 1, 8192) && integer(item.height, 1, 8192)
      && object(item.operation) && typeof item.operation.id === "string" && typeof item.operation.state === "string"
      && integer(item.operation.row_version, 1, Number.MAX_SAFE_INTEGER) && (item.composite === null || isComposite(item.composite)));
}
export function isCompositionDraft(v: unknown): v is ImageSetCompositionDraft {
  return object(v) && ["id", "image_set_id", "generation_id", "generation_item_id", "source_composite_id", "copy"].every(
    (key) => typeof v[key] === "string") && integer(v.row_version, 1, Number.MAX_SAFE_INTEGER)
    && language(v.language) && isOverlayLayout(v.layout) && (v.accepted_operation_id === null || typeof v.accepted_operation_id === "string")
    && (v.input_sha256 === null || typeof v.input_sha256 === "string");
}
export function generationWriteResponse(value: unknown, route: string): boolean | null {
  const parts = route.split(":");
  if (parts[2] === "generations") return isGeneration(value) && value.image_set_id === parts[1]
    && (parts.length === 3 || value.id === parts[3]);
  if (route.includes(":composites:") || route.includes(":compositions:")) {
    const draft = route.endsWith(":confirm") && object(value) ? value.draft : value;
    return isCompositionDraft(draft) && draft.image_set_id === parts[1]
      && (parts[2] === "composites" ? draft.source_composite_id === parts[3] : draft.id === parts[3])
      && (!route.endsWith(":confirm") || object(value) && typeof value.operation_id === "string"
        && draft.accepted_operation_id === value.operation_id);
  }
  return null;
}
export const compositionPointerKey = (rootId: string, compositeId: string) => `productflow.image-set.composition:${rootId}:${compositeId}`;
