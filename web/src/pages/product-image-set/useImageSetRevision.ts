import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetRevisionDraft, ImageSetRevisionInput } from "../../lib/types";
import type { useImageSet } from "./useImageSet";

interface Editor { baseVersion: number; input: ImageSetRevisionInput }
const inputOf = (draft: ImageSetRevisionDraft): ImageSetRevisionInput => ({ prompt: draft.prompt, copy: draft.copy ?? null, selected_asset_ids: draft.selected_asset_ids });
const signature = (input: ImageSetRevisionInput) => JSON.stringify(input);
function readEditor(key: string, draft: ImageSetRevisionDraft): Editor {
  const raw = sessionStorage.getItem(key);
  if (!raw) return { baseVersion: draft.row_version, input: inputOf(draft) };
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object") throw new Error("invalid_revision_cache");
  const saved = value as Editor;
  if (!Number.isInteger(saved.baseVersion) || saved.baseVersion < 1 || typeof saved.input?.prompt !== "string"
    || (draft.source_composite.render_mode === "native" && typeof saved.input.copy !== "string")
    || !Array.isArray(saved.input.selected_asset_ids) || !saved.input.selected_asset_ids.every((id) => typeof id === "string")) {
    throw new Error("invalid_revision_cache");
  }
  return { ...saved, input: { ...saved.input, copy: saved.input.copy ?? null } };
}

export function useImageSetRevision(state: ReturnType<typeof useImageSet>, initial: ImageSetRevisionDraft, onAccepted: (roundId: string) => void) {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const key = `productflow.image-set.revision-editor:${initial.image_set_id}:${initial.id}`;
  const [loaded] = useState(() => {
    try { return { editor: readEditor(key, initial), damaged: false }; }
    catch { return { editor: { baseVersion: initial.row_version, input: inputOf(initial) }, damaged: true }; }
  });
  const [editor, setEditor] = useState(loaded.editor);
  const [damaged, setDamaged] = useState(loaded.damaged);
  const [error, setError] = useState("");
  const queryKey = ["image-set-revision", initial.image_set_id, initial.id];
  const query = useQuery({ queryKey, queryFn: () => api.getImageSetRevision(initial.image_set_id, initial.id),
    initialData: initial, retry: false, refetchOnWindowFocus: true });
  const server = query.data;
  const dirty = signature(editor.input) !== signature(inputOf(server));
  const conflict = editor.baseVersion !== server.row_version;
  const disabled = state.busy || state.pending || damaged || Boolean(server.accepted_operation_id);
  const capacityBlocked = server.input_max_count < 2 || editor.input.selected_asset_ids.length + 1 > server.input_max_count;
  const ready = !dirty && !conflict && !capacityBlocked && server.preflight?.ready === true && Boolean(server.input_sha256);
  function store(next: Editor) {
    setEditor(next);
    try { sessionStorage.setItem(key, JSON.stringify(next)); setError(""); }
    catch { setError(t("sets.composition.cacheFailed")); }
  }
  function adopt(draft: ImageSetRevisionDraft) {
    queryClient.setQueryData(queryKey, draft);
    store({ baseVersion: draft.row_version, input: inputOf(draft) });
  }
  function perform(work: () => Promise<void>) {
    state.planActions.perform(async () => {
      try { await work(); }
      catch (failure) { void queryClient.invalidateQueries({ queryKey }); throw failure; }
    });
  }
  return {
    server, input: editor.input, disabled, dirty, conflict, damaged, ready, capacityBlocked,
    error: error || (query.error ? t("sets.revision.loadFailed") : ""),
    change: (input: ImageSetRevisionInput) => { if (!disabled) store({ ...editor, input }); },
    reload: () => perform(async () => { adopt(await api.getImageSetRevision(initial.image_set_id, initial.id)); setDamaged(false); }),
    save: () => {
      if (disabled || conflict || capacityBlocked) return;
      perform(async () => {
        const saved = dirty ? await api.saveImageSetRevision(server, editor.input) : server;
        adopt(saved);
        adopt(await api.preflightImageSetRevision(saved));
      });
    },
    confirm: (acknowledge: boolean) => {
      if (disabled || !ready || server.has_uncertain_request && !acknowledge) return;
      perform(async () => {
        const accepted = await api.confirmImageSetRevision(server, acknowledge);
        adopt(accepted.draft); onAccepted(accepted.generation_id);
      });
    },
  };
}
