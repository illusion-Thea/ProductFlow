import type { ImageSetRevisionDraft, ImageSetRevisionInput } from "../../../lib/types";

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
