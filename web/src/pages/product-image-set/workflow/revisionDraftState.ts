import type { QueryClient } from "@tanstack/react-query";
import type { ImageSetIntent } from "../../../lib/imageSetIntent";
import type { ImageSetRevisionDraft, ImageSetRevisionInput } from "../../../lib/types";

export function workflowRevisionPointer(environment: string, root: string, context: string, item: string) {
  return `productflow.workflow.revision:${environment}:${root}:${context}:${item}`;
}

export interface RevisionInput extends ImageSetRevisionInput { baseVersion: number; dirty: boolean }
export function revisionInput(draft: ImageSetRevisionDraft): RevisionInput {
  return { prompt: draft.prompt, copy: draft.copy, selected_asset_ids: draft.selected_asset_ids,
    natural_language_feedback: draft.natural_language_feedback ?? "", baseVersion: draft.row_version, dirty: false };
}
export function restoreRevisionInput(raw: string | null, draft: ImageSetRevisionDraft): RevisionInput {
  try {
    const saved = JSON.parse(raw ?? "null") as RevisionInput | null;
    if (saved?.dirty && typeof saved.prompt === "string" && typeof saved.copy === "string"
      && typeof saved.natural_language_feedback === "string" && Number.isInteger(saved.baseVersion)
      && saved.baseVersion > 0 && Array.isArray(saved.selected_asset_ids)
      && saved.selected_asset_ids.includes(draft.assets[0].id) && new Set(saved.selected_asset_ids).size === saved.selected_asset_ids.length
      && saved.selected_asset_ids.every((id) => draft.assets.some((asset) => asset.id === id))) return saved;
  } catch { /* Invalid backups never replace the server's saved input. */ }
  return revisionInput(draft);
}

export function matchesRevisionSave(input: RevisionInput, draft: ImageSetRevisionDraft) {
  return input.baseVersion <= draft.row_version && input.prompt === draft.prompt && input.copy === draft.copy
    && input.natural_language_feedback === (draft.natural_language_feedback ?? "")
    && input.selected_asset_ids.length === draft.selected_asset_ids.length
    && draft.selected_asset_ids.every((id) => input.selected_asset_ids.includes(id));
}

export function cacheRevision(cache: QueryClient, draft: ImageSetRevisionDraft) {
  return cache.setQueryData<ImageSetRevisionDraft>(["image-set-revision", draft.image_set_id, draft.id],
    (current) => current && current.row_version > draft.row_version ? current : draft);
}

// Both the slot and the fallback resolver can receive the same committed PATCH after a lost response.
export function recoverWorkflowRevision(cache: QueryClient, intent: ImageSetIntent, draft: ImageSetRevisionDraft) {
  const current = cacheRevision(cache, draft);
  if (!draft.context_id || !draft.item_id) return;
  const pointer = workflowRevisionPointer(intent.environment, draft.image_set_id, draft.context_id, draft.item_id);
  if (!sessionStorage.getItem(pointer) || intent.route.endsWith(":image-revisions")) sessionStorage.setItem(pointer, draft.id);
  if (!intent.route.endsWith(":update") || current?.row_version !== draft.row_version) return;
  const key = `${pointer}:${draft.id}`;
  const input = restoreRevisionInput(sessionStorage.getItem(key), draft);
  if (input.dirty && matchesRevisionSave(input, draft)) {
    sessionStorage.setItem(key, JSON.stringify(revisionInput(draft)));
    return draft.id;
  }
}
