import type { ImageSetComposite, ImageSetCompositionDraft, ImageSetGeneration, ImageSetOverlayLayout,
  ImageSetRevisionDraft, ImageSetSelection } from "./imageSetGenerationTypes";

const object = (v: unknown): v is Record<string, unknown> => Boolean(v && typeof v === "object" && !Array.isArray(v));
const integer = (v: unknown, min: number, max: number) => typeof v === "number" && Number.isInteger(v) && v >= min && v <= max;
export function isOverlayLayout(v: unknown): v is ImageSetOverlayLayout {
  return object(v) && integer(v.x, 0, 8192) && integer(v.y, 0, 8192) && integer(v.box_width, 1, 8192)
    && integer(v.box_height, 1, 8192) && integer(v.font_size, 8, 256) && integer(v.line_spacing, 0, 128)
    && ["left", "center", "right"].includes(String(v.align)) && typeof v.negative_space === "string"
    && [v.text_color, v.background_color].every((c) => typeof c === "string" && /^#[0-9a-fA-F]{6}$/.test(c));
}
const language = (v: unknown) => typeof v === "string" && ["zh", "ms", "id", "fil"].includes(v);
const validRendering = (v: Record<string, unknown>) => v.render_mode === "native" ? v.layout === null
  : (v.render_mode === undefined || v.render_mode === "local_overlay") && isOverlayLayout(v.layout);
export function isComposite(v: unknown): v is ImageSetComposite {
  return object(v) && ["id", "item_id", "generation_id", "generation_item_id", "copy", "sha256", "preview_url", "download_url", "prompt"].every(
    (key) => typeof v[key] === "string") && language(v.language) && validRendering(v)
    && (v.render_mode === "native" ? v.base_artifact_id === null : typeof v.base_artifact_id === "string")
    && integer(v.version_no, 1, Number.MAX_SAFE_INTEGER) && integer(v.width, 1, 8192) && integer(v.height, 1, 8192)
    && typeof v.is_late === "boolean" && ["undecided", "adopted", "discarded"].includes(String(v.feedback))
    && integer(v.feedback_version, 0, Number.MAX_SAFE_INTEGER);
}
export function isGeneration(v: unknown): v is ImageSetGeneration {
  return object(v) && typeof v.id === "string" && typeof v.image_set_id === "string" && language(v.language)
    && (v.workflow_mode === "reference_guided" ? v.plan_version_id === null && typeof v.context_id === "string"
      : (v.workflow_mode === undefined || v.workflow_mode === "planned") && typeof v.plan_version_id === "string" && v.context_id == null)
    && integer(v.row_version, 1, Number.MAX_SAFE_INTEGER)
    && (v.confirmation_mode === undefined || ["all", "per_slot"].includes(String(v.confirmation_mode)))
    && integer(v.status_version, 1, Number.MAX_SAFE_INTEGER) && ["active", "finished", "cancelled"].includes(String(v.state))
    && (v.kind === "whole" && v.source_composite_id === null || v.kind === "single_revision" && typeof v.source_composite_id === "string")
    && typeof v.cancel_requested === "boolean" && Array.isArray(v.items) && v.items.length > 0 && v.items.every((item) =>
      object(item) && typeof item.id === "string" && typeof item.item_id === "string" && validRendering(item)
      && ["purpose", "copy", "prompt"].every((key) => typeof item[key] === "string")
      && integer(item.width, 1, 8192) && integer(item.height, 1, 8192)
      && (item.row_version === undefined && v.confirmation_mode !== "per_slot" || integer(item.row_version, 1, Number.MAX_SAFE_INTEGER))
      && (item.operation === null ? v.confirmation_mode === "per_slot" && item.composite === null && item.current_composite === null
        : object(item.operation) && typeof item.operation.id === "string" && typeof item.operation.state === "string"
          && integer(item.operation.row_version, 1, Number.MAX_SAFE_INTEGER)) && (item.composite === null || isComposite(item.composite)
        && item.composite.generation_item_id === item.id && item.composite.generation_id === v.id && item.composite.item_id === item.item_id)
      && integer(item.selection_version, 0, Number.MAX_SAFE_INTEGER)
      && (item.current_composite === null || isComposite(item.current_composite) && item.current_composite.generation_item_id === item.id
        && item.current_composite.generation_id === v.id && item.current_composite.item_id === item.item_id && item.current_composite.feedback === "adopted"));
}
export function isSelection(v: unknown): v is ImageSetSelection {
  return object(v) && ["image_set_id", "generation_id", "generation_item_id"].every((key) => typeof v[key] === "string")
    && (v.composite_id === null || typeof v.composite_id === "string") && integer(v.row_version, 0, Number.MAX_SAFE_INTEGER);
}
export function isRevisionDraft(v: unknown): v is ImageSetRevisionDraft {
  return object(v) && typeof v.id === "string" && typeof v.image_set_id === "string" && typeof v.prompt === "string"
    && integer(v.row_version, 1, Number.MAX_SAFE_INTEGER) && isComposite(v.source_composite)
    && (v.source_composite.render_mode === "native" ? typeof v.copy === "string" : v.copy == null)
    && typeof v.source_base_url === "string" && typeof v.model === "string" && typeof v.is_mock === "boolean"
    && typeof v.creates_new_round === "boolean" && integer(v.input_max_count, 1, 6)
    && typeof v.has_uncertain_request === "boolean"
    && Array.isArray(v.assets) && v.assets.length > 0 && v.assets.every((asset, index) => object(asset)
      && typeof asset.id === "string" && typeof asset.name === "string" && typeof asset.preview_url === "string"
      && asset.primary === (index === 0) && integer(asset.width, 1, Number.MAX_SAFE_INTEGER) && integer(asset.height, 1, Number.MAX_SAFE_INTEGER))
    && Array.isArray(v.selected_asset_ids) && v.selected_asset_ids.length > 0
    && new Set(v.selected_asset_ids).size === v.selected_asset_ids.length
    && v.selected_asset_ids.includes((v.assets[0] as { id: string }).id)
    && v.selected_asset_ids.every((id) => typeof id === "string" && (v.assets as { id: string }[]).some((asset) => asset.id === id))
    && (v.input_sha256 === null || typeof v.input_sha256 === "string")
    && (v.accepted_operation_id === null || typeof v.accepted_operation_id === "string");
}
export function isCompositionDraft(v: unknown): v is ImageSetCompositionDraft {
  return object(v) && ["id", "image_set_id", "generation_id", "generation_item_id", "source_composite_id", "copy"].every(
    (key) => typeof v[key] === "string") && integer(v.row_version, 1, Number.MAX_SAFE_INTEGER)
    && language(v.language) && isOverlayLayout(v.layout) && (v.accepted_operation_id === null || typeof v.accepted_operation_id === "string")
    && (v.input_sha256 === null || typeof v.input_sha256 === "string");
}
export function generationWriteResponse(value: unknown, route: string): boolean | null {
  const parts = route.split(":");
  if (parts[2] === "slots") return parts.length === 6 && ["save", "confirm"].includes(parts[5])
    && isGeneration(value) && value.image_set_id === parts[1] && value.id === parts[3]
    && value.confirmation_mode === "per_slot" && value.items.some((item) => item.id === parts[4]
      && (parts[5] === "save" || item.operation !== null));
  if (parts[2] === "composites" && parts[4] === "feedback") return object(value) && isComposite(value.composite)
    && value.composite.id === parts[3] && isSelection(value.selection) && value.selection.image_set_id === parts[1]
    && value.selection.generation_item_id === value.composite.generation_item_id
    && value.selection.generation_id === value.composite.generation_id
    && (value.composite.feedback === "adopted" || value.selection.composite_id !== value.composite.id);
  if (parts[2] === "generations" && parts[4] === "items" && parts[6] === "selection") return isSelection(value)
    && value.image_set_id === parts[1] && value.generation_id === parts[3] && value.generation_item_id === parts[5];
  if (parts[2] === "image-revisions" || parts[2] === "composites" && parts[4] === "image-revisions") {
    const draft = route.endsWith(":confirm") && object(value) ? value.draft : value;
    return isRevisionDraft(draft) && draft.image_set_id === parts[1]
      && (parts[2] === "composites" ? draft.source_composite.id === parts[3] : draft.id === parts[3])
      && (!route.endsWith(":confirm") || object(value) && typeof value.operation_id === "string"
        && draft.accepted_operation_id === value.operation_id && typeof value.generation_id === "string"
        && (draft.creates_new_round ? value.generation_id !== draft.source_composite.generation_id
          : value.generation_id === draft.source_composite.generation_id));
  }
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
export const revisionPointerKey = (rootId: string, compositeId: string) => `productflow.image-set.revision:${rootId}:${compositeId}`;
