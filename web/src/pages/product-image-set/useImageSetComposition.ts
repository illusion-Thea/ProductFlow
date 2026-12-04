import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { executionErrorMessage } from "../../lib/executionErrors";
import { isOverlayLayout } from "../../lib/imageSetGenerationContracts";
import { useI18n } from "../../lib/preferences";
import type { ImageSetCompositionDraft, ImageSetCompositionInput } from "../../lib/types";
import type { useImageSet } from "./useImageSet";

interface Editor { baseVersion: number; input: ImageSetCompositionInput }
const inputOf = (draft: ImageSetCompositionDraft): ImageSetCompositionInput => ({ copy: draft.copy, layout: draft.layout });
const signature = (input: ImageSetCompositionInput) => JSON.stringify(input);
function readEditor(key: string, draft: ImageSetCompositionDraft) {
  const raw = sessionStorage.getItem(key);
  if (!raw) return { baseVersion: draft.row_version, input: inputOf(draft) };
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object") throw new Error("invalid_composition_cache");
  const editor = value as Editor;
  if (!Number.isInteger(editor.baseVersion) || editor.baseVersion < 1 || typeof editor.input?.copy !== "string"
    || !isOverlayLayout(editor.input.layout)) throw new Error("invalid_composition_cache");
  return editor;
}

export function useImageSetComposition(state: ReturnType<typeof useImageSet>, initial: ImageSetCompositionDraft, onAccepted: () => void) {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const key = `productflow.image-set.composition-editor:${initial.id}`;
  const [loaded] = useState(() => {
    try { return { editor: readEditor(key, initial), damaged: false }; }
    catch { return { editor: { baseVersion: initial.row_version, input: inputOf(initial) }, damaged: true }; }
  });
  const [editor, setEditor] = useState(loaded.editor);
  const [damaged, setDamaged] = useState(loaded.damaged);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<{ url: string; signature: string } | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const previewController = useRef<AbortController | null>(null);
  const previewUrl = useRef<string | null>(null);
  const queryKey = ["image-set-composition", initial.image_set_id, initial.id];
  const query = useQuery({ queryKey, queryFn: () => api.getImageSetComposition(initial.image_set_id, initial.id),
    initialData: initial, retry: false });
  const server = query.data;
  const dirty = signature(editor.input) !== signature(inputOf(server));
  const conflict = editor.baseVersion !== server.row_version;
  const disabled = state.busy || state.pending || damaged || Boolean(server.accepted_operation_id);
  const stalePreview = preview ? preview.signature !== signature(editor.input) : signature(editor.input) !== signature(inputOf(initial));
  useEffect(() => () => {
    previewController.current?.abort();
    if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
  }, []);

  function store(next: Editor) {
    setEditor(next);
    try { sessionStorage.setItem(key, JSON.stringify(next)); setError(""); }
    catch { setError(t("sets.composition.cacheFailed")); }
  }
  function adopt(draft: ImageSetCompositionDraft) {
    queryClient.setQueryData(queryKey, draft);
    store({ baseVersion: draft.row_version, input: inputOf(draft) });
  }
  async function render(draft: ImageSetCompositionDraft, input: ImageSetCompositionInput) {
    previewController.current?.abort();
    const controller = new AbortController(); previewController.current = controller;
    setPreviewing(true);
    try {
      const blob = await api.previewImageSetComposition(draft, input, controller.signal);
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      if (previewUrl.current) URL.revokeObjectURL(previewUrl.current);
      previewUrl.current = url;
      setPreview({ url, signature: signature(input) }); setError("");
    } catch (failure) {
      if (!controller.signal.aborted) setError(executionErrorMessage(failure, t));
    } finally { if (previewController.current === controller) setPreviewing(false); }
  }
  return {
    server, input: editor.input, dirty, conflict, disabled, damaged, preview: preview?.url, previewing, stalePreview,
    error: error || (query.error ? t("sets.composition.unavailable") : ""),
    ready: !dirty && !conflict && !stalePreview && server.preflight?.ready === true && Boolean(server.input_sha256),
    change: (input: ImageSetCompositionInput) => { if (!disabled) store({ ...editor, input }); },
    previewNow: () => { if (!disabled && !conflict) void render(server, editor.input); },
    reload: () => state.planActions.perform(async () => {
      const fresh = await api.getImageSetComposition(initial.image_set_id, initial.id);
      adopt(fresh); setDamaged(false); setPreview(null);
      if (previewUrl.current) { URL.revokeObjectURL(previewUrl.current); previewUrl.current = null; }
    }),
    save: () => {
      if (disabled || conflict) return;
      state.planActions.perform(async () => {
        const saved = dirty ? await api.saveImageSetComposition(server, editor.input) : server;
        adopt(saved);
        const checked = await api.preflightImageSetComposition(saved);
        adopt(checked);
        if (checked.preflight?.ready === true) await render(checked, inputOf(checked));
      });
    },
    confirm: () => {
      if (disabled || dirty || conflict || stalePreview || server.preflight?.ready !== true) return;
      state.planActions.perform(async () => {
        const accepted = await api.confirmImageSetComposition(server);
        adopt(accepted.draft);
        onAccepted();
      });
    },
  };
}
