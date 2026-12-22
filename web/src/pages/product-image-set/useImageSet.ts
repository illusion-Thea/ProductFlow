import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api, ApiError } from "../../lib/api";
import { imageSetIntentsChanged } from "../../lib/imageSetIntent";
import { isWorkflowDraft, isWorkflowReference } from "../../lib/imageSetWorkflowContracts";
import { cacheRevision, recoverWorkflowRevision } from "./workflow/revisionDraftState";
import { workflowT } from "./workflow/messages";
import { retainWorkflowUpload } from "./workflow/recoveredUpload";
import { executionErrorMessage } from "../../lib/executionErrors";
import { compositionPointerKey, isCompositionDraft, isRevisionDraft, revisionPointerKey } from "../../lib/imageSetGenerationContracts";
import { useI18n } from "../../lib/preferences";
import type { ImageSetAction, ImageSetDetail, ImageSetDraft, ImageSetStatus } from "../../lib/types";
import { createDraft, normalizeDraft, validCounts, validImage } from "./model";
import { resolveRetainedUpload, retainOtherUploads, uploadOneByOne, type RetainedUpload } from "./uploadQueue";

interface Editor { id: string | null; draft: ImageSetDraft; baseVersion: number; dirty: boolean; loaded: boolean }
const cacheKey = (id: string | null) => `productflow.image-set.draft:${id ?? "new"}`;
function pendingWrite(rootId?: string | null) {
  try { return api.pendingImageSetWrites().find((row) => !rootId || !row.scope || row.scope.rootId === rootId || row.scope.rootId === "create"); }
  catch { return null; } // Keep writes blocked while a damaged receipt is unresolved.
}
function cachedEditor(id: string | null, record?: ImageSetDetail): Editor {
  const fallback = { id, draft: normalizeDraft(record?.draft ?? createDraft()), baseVersion: record?.row_version ?? 0,
    dirty: false, loaded: !id || Boolean(record) };
  try {
    const saved = JSON.parse(sessionStorage.getItem(cacheKey(id)) ?? "null") as Editor | null;
    if (saved?.id === id && saved.dirty && Number.isInteger(saved.baseVersion)
      && saved.draft?.sizes?.main && saved.draft?.sizes?.detail && validCounts(saved.draft)
      && (typeof saved.draft.product_info_text === "string" || saved.draft.info
        && Object.values(saved.draft.info).every((value) => typeof value === "string"))) {
      return { ...saved, draft: normalizeDraft(saved.draft), loaded: true };
    }
  } catch { /* An invalid local cache cannot replace the server record. */ }
  return fallback;
}

export function useImageSet() {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const id = params.get("set");
  const [editor, setEditor] = useState<Editor>(() => cachedEditor(id));
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [receipt, setPending] = useState(() => pendingWrite(id));
  const pending = receipt !== undefined;
  const [recoveredId, setRecoveredId] = useState<string | null>(null);
  const [failedUpload, setFailedUpload] = useState<RetainedUpload | null>(null);
  const [uploading, setUploading] = useState(false);
  const [clearing, setClearing] = useState(false);
  const inFlight = useRef(false);
  const routeId = useRef(id);
  const requestedVersion = useRef("");
  const detailQuery = useQuery({ queryKey: ["image-set", id], queryFn: () => api.getImageSet(id!), enabled: Boolean(id),
    retry: false, refetchOnWindowFocus: true });
  const runtime = useQuery({ queryKey: ["runtime-config"], queryFn: api.getRuntimeConfig });
  const statusQuery = useQuery({ queryKey: ["image-set-status", id], queryFn: () => api.getImageSetStatus(id!),
    enabled: Boolean(id), retry: false, refetchOnWindowFocus: true,
    refetchInterval: (query) => query.state.error ? false
      : query.state.data?.active_analysis_operation_id || query.state.data?.active_planning_operation_id ? 1000 : false });
  const server = detailQuery.data;
  const status = statusQuery.data;
  const active = status && (!server || status.row_version >= server.row_version)
    ? status.active_analysis_operation_id || status.active_planning_operation_id
    : server?.active_analysis_operation_id || server?.active_planning_operation_id;
  const locked = Boolean(active);
  const conflict = Boolean(server && editor.loaded && editor.dirty && editor.baseVersion !== server.row_version);

  useEffect(() => {
    const refresh = () => setPending(pendingWrite(id));
    refresh();
    window.addEventListener(imageSetIntentsChanged, refresh);
    window.addEventListener("storage", refresh);
    return () => { window.removeEventListener(imageSetIntentsChanged, refresh); window.removeEventListener("storage", refresh); };
  }, [id]);

  useEffect(() => {
    if (routeId.current !== id) { routeId.current = id; setEditor(cachedEditor(id, server)); return; }
    // A newly saved record may render before React Router commits its URL.
    // Preserve the accepted record during that transition.
    if (editor.id !== id) return;
    if (!id || !server || server.id !== id) return;
    if (!editor.loaded) setEditor(cachedEditor(id, server));
    else if (!editor.dirty && editor.baseVersion !== server.row_version) {
      setEditor({ id, draft: normalizeDraft(server.draft), baseVersion: server.row_version, dirty: false, loaded: true });
    }
  }, [id, server, editor.id, editor.loaded, editor.dirty, editor.baseVersion]);

  useEffect(() => {
    if (!status || status.id !== id || (server && status.row_version <= server.row_version)) return;
    const key = `${id}:${status.row_version}`;
    if (requestedVersion.current === key) return;
    requestedVersion.current = key;
    void queryClient.invalidateQueries({ queryKey: ["image-set", id] });
    void queryClient.invalidateQueries({ queryKey: ["image-sets"] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-analyses", id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-plan", id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-plan-history", id] });
  }, [status, server?.row_version, id, queryClient]);

  const mutation = useMutation({ mutationFn: (work: () => Promise<void>) => work(), retry: false,
    onError: (failure) => {
      setError(failure instanceof Error && /[\u4e00-\u9fff]/.test(failure.message)
        ? failure.message : executionErrorMessage(failure, t));
      if (failure instanceof ApiError && failure.status === 409) {
        void queryClient.invalidateQueries({ queryKey: ["image-set", id] });
        void queryClient.invalidateQueries({ queryKey: ["image-set-status", id] });
        void queryClient.invalidateQueries({ queryKey: ["image-set-plan", id] });
      }
      if (failure instanceof ApiError && failure.status === 401) void queryClient.invalidateQueries({ queryKey: ["verified-session"] });
    },
    onSettled: () => { setPending(pendingWrite(id)); inFlight.current = false; },
  });

  function perform(work: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setError(""); setNotice("");
    mutation.mutate(work);
  }
  function adopt(record: ImageSetDetail) {
    queryClient.setQueryData(["image-set", record.id], record);
    setEditor({ id: record.id, draft: normalizeDraft(record.draft), baseVersion: record.row_version, dirty: false, loaded: true });
    sessionStorage.removeItem(cacheKey(editor.id));
    if (record.id !== id) setParams({ set: record.id }, { replace: true });
    void queryClient.invalidateQueries({ queryKey: ["image-sets"] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-plan", record.id] });
  }
  function applyStatus(next: ImageSetStatus) {
    queryClient.setQueryData(["image-set-status", next.id], next);
    void queryClient.invalidateQueries({ queryKey: ["image-set", next.id] });
  }
  function changeDraft(draft: ImageSetDraft) {
    if (inFlight.current || locked) return;
    if (!validCounts(draft)) { setError(t("sets.limit")); return; }
    const next = { ...editor, draft, dirty: true };
    setEditor(next); setError(""); setNotice("");
    try { sessionStorage.setItem(cacheKey(id), JSON.stringify(next)); }
    catch { setError(t("sets.operationFailed")); }
  }
  async function save() {
    const limit = runtime.data?.image_set_info_max_length ?? 16000;
    if ([...editor.draft.product_info_text].length > limit) {
      throw new Error(t("sets.analysisTooLong", { max: limit }));
    }
    if ([...editor.draft.user_supplementary_input].length > limit) {
      throw new Error(t("sets.supplementTooLong", { max: limit }));
    }
    const saved = editor.id ? queryClient.getQueryData<ImageSetDetail>(["image-set", editor.id]) : undefined;
    if (editor.id && !saved) throw new Error(t("sets.loadFailed"));
    const record = await api.saveImageSet(editor.draft, saved ? { ...saved, row_version: editor.baseVersion } : undefined);
    adopt(record);
    return record;
  }
  function uploadFiles(files: File[], replace?: string, others: RetainedUpload | null = failedUpload) {
    if (locked || pending || conflict || !editor.loaded || editor.id !== id) return;
    if (others && others.replace !== replace) { setError(t("sets.finishRetainedUpload")); return; }
    perform(async () => {
      setUploading(true);
      try {
        const maxAssets = runtime.data?.image_set_max_assets ?? 6;
        const selected = replace ? files.slice(0, 1) : files;
        if (!selected.length) return;
        const selection = { files: selected, replace, issues: [] };
        setFailedUpload(retainOtherUploads(selection, others));
        const record = await save();
        await uploadOneByOne(record, selection, {
          validate: async (file, current) => {
            if (!replace && current.assets.length >= maxAssets) throw new Error(t("sets.runtimeFileLimit", { count: maxAssets }));
            if (!validImage(file)) throw new Error(t("sets.runtimeFileInvalid", { name: file.name }));
            // The backend checks decoded content and the image-set-specific pixel ceiling.
            // Avoid allocating a full-size browser bitmap just to upload a high-resolution original.
          },
          submit: (current, file, replaceId) => api.uploadImageSetAssets(current, [file], replaceId),
          isUncertain: () => pendingWrite() !== undefined,
          describeError: (failure) => failure instanceof Error && /[\u4e00-\u9fff]/.test(failure.message)
            ? failure.message : executionErrorMessage(failure, t),
          onRecord: adopt,
          onRemaining: (remaining) => setFailedUpload(retainOtherUploads(remaining, others)),
        });
        if (replace && files.length > 1) setNotice(t("sets.replaceOneOnly"));
      } finally { setUploading(false); }
    });
  }
  function analyze(acknowledge = false) {
    perform(async () => { const record = await save(); applyStatus((await api.analyzeImageSet(record, acknowledge)).status); });
  }
  function action(actionName: ImageSetAction, acknowledge = false) {
    perform(async () => {
      if (!id) return;
      const current = await api.getImageSetStatus(id);
      applyStatus((await api.imageSetAction(current, actionName, acknowledge)).status);
      // Cancel acknowledgement releases inputs. Preserve any pre-existing local draft.
      const record = await api.getImageSet(id);
      queryClient.setQueryData(["image-set", id], record);
      if (!editor.dirty) adopt(record);
    });
  }
  function selectSet(nextId: string | null) {
    if (inFlight.current || pending) return;
    sessionStorage.removeItem(cacheKey(id));
    if (!nextId) sessionStorage.removeItem(cacheKey(null));
    setParams(nextId ? { set: nextId } : {});
    setEditor(cachedEditor(nextId)); setError(""); setNotice(""); setFailedUpload(null);
  }
  function resolveWrite() {
    perform(async () => {
      if (receipt === null) throw new Error(workflowT("receiptUnavailable"));
      if (!receipt) return;
      const intent = api.pendingImageSetWrite(receipt.key);
      if (!intent) return;
      const outcome = await api.resolveImageSetWrite(intent.key);
      if (outcome.status === "committed" && outcome.response) {
        const record = outcome.response;
        const revisionDraft = isRevisionDraft(record) ? record : "draft" in record && isRevisionDraft(record.draft) ? record.draft : null;
        const compositionDraft = isCompositionDraft(record) ? record : "draft" in record && isCompositionDraft(record.draft) ? record.draft : null;
        if (intent.scope && isWorkflowReference(record, intent.scope.rootId, intent.environment)) {
          retainWorkflowUpload(record, intent.scope);
          queryClient.setQueryData(["image-set-reference", record.set_id, record.id], record);
        } else if (intent.scope?.contextId && intent.scope.itemId
          && isWorkflowDraft(record, intent.scope.rootId, intent.scope.contextId, intent.scope.itemId, intent.environment)) {
          void queryClient.invalidateQueries({ queryKey: ["image-set-slot-draft", record.set_id, record.context_id, record.item_id] });
        } else if ("assets" in record && "draft" in record) {
          const cached = queryClient.getQueryData<ImageSetDetail>(["image-set", record.id]);
          const current = cached && cached.row_version > record.row_version ? cached : record;
          queryClient.setQueryData(["image-set", record.id], current);
          if (record.id !== id) setRecoveredId(record.id);
          else if (!editor.dirty) adopt(current);
          void queryClient.invalidateQueries({ queryKey: ["image-set", record.id] });
          void queryClient.invalidateQueries({ queryKey: ["image-set-status", record.id] });
        } else if (revisionDraft) {
          const draft = revisionDraft;
          if (draft.context_id && draft.item_id) {
            recoverWorkflowRevision(queryClient, intent, draft);
            window.dispatchEvent(new Event(imageSetIntentsChanged));
          } else {
            cacheRevision(queryClient, draft);
            sessionStorage.setItem(revisionPointerKey(draft.image_set_id, draft.source_composite.id), draft.id);
          }
        } else if (compositionDraft) {
          const draft = compositionDraft;
          queryClient.setQueryData(["image-set-composition", draft.image_set_id, draft.id], draft);
          sessionStorage.setItem(compositionPointerKey(draft.image_set_id, draft.source_composite_id), draft.id);
        } else if ("variants" in record && "composite_id" in record) {
          queryClient.setQueryData(["image-set-exports", record.image_set_id, record.composite_id], record);
          void queryClient.invalidateQueries({ queryKey: ["image-set-exports", record.image_set_id, record.composite_id] });
        } else if ("image_set_id" in record) {
          // A plan receipt is historical evidence; fetch the current head without discarding local edits.
          void queryClient.invalidateQueries({ queryKey: ["image-set", record.image_set_id] });
          void queryClient.invalidateQueries({ queryKey: ["image-set-status", record.image_set_id] });
          void queryClient.invalidateQueries({ queryKey: ["image-set-plan", record.image_set_id] });
          void queryClient.invalidateQueries({ queryKey: ["image-set-plan-history", record.image_set_id] });
        } else if ("status" in record) applyStatus(record.status);
      }
      const rootId = intent?.route.split(":")[1];
      if (rootId && rootId !== "create") {
        for (const key of ["image-set-workflow-contexts", "image-set-workflow-status", "image-set-slot-draft", "image-set-slot-prompts"]) {
          void queryClient.invalidateQueries({ queryKey: [key, rootId] });
        }
        for (const key of ["image-set-generations", "image-set-generation", "image-set-generation-status", "image-set-composites", "image-set-composition",
          "image-set-active-generation", "image-set-composite", "image-set-feedback-history", "image-set-selection-history", "image-set-revision"]) {
          void queryClient.invalidateQueries({ queryKey: [key, rootId] });
        }
      }
      if (intent?.route.endsWith(":assets")) setFailedUpload((upload) => resolveRetainedUpload(upload, outcome.status === "committed"));
      setNotice(t("sets.resolvedWrite"));
      void queryClient.invalidateQueries({ queryKey: ["image-sets"] });
    });
  }
  function clearAssets() {
    if (locked || pending || conflict || !editor.loaded || editor.id !== id || !server?.assets.length) return;
    perform(async () => {
      setClearing(true);
      try {
        let record = await save();
        const selected = record.assets.map((asset) => asset.id);
        for (const assetId of selected) {
          record = await api.removeImageSetAsset(record, assetId);
          adopt(record);
        }
      } finally { setClearing(false); }
    });
  }
  const uploadNames = failedUpload?.files.map((file) => file.name) ?? [];
  const uploadRequest = !failedUpload ? { status: "idle" as const }
    : pending && failedUpload.uncertainFile ? { status: "unknown" as const, fileNames: uploadNames, replaceId: failedUpload.replace }
    : uploading ? { status: "processing" as const, fileNames: uploadNames, replaceId: failedUpload.replace }
    : { status: "failed" as const, fileNames: uploadNames, replaceId: failedUpload.replace,
      items: failedUpload.files.map((file) => ({ name: file.name,
        error: failedUpload.issues.find((issue) => issue.file === file)?.message })),
      error: failedUpload.issues.map((issue) => issue.message).join("\n") || error || t("sets.uploadFailed") };
  return {
    id, draft: editor.draft, dirty: editor.dirty, loaded: editor.loaded && editor.id === id, server, status, runtime: runtime.data,
    images: (server?.assets ?? []).map((asset) => ({ id: asset.id, name: asset.filename, url: api.toApiUrl(asset.preview_url),
      originalBytes: asset.byte_size, processedBytes: asset.processed_byte_size ?? undefined,
      width: asset.width, height: asset.height })),
    error: error || (detailQuery.error || statusQuery.error ? t("sets.loadFailed") : ""), setError, notice,
    pending, pendingKey: receipt?.key, recoveredId, conflict, locked, busy: mutation.isPending, failedUpload, clearing,
    uploadRequest,
    uploadDisabledReason: locked ? t(status?.active_planning_operation_id ? "sets.planningLocked" : "sets.analysisLocked") : pending ? t("sets.pendingWrite")
      : conflict ? t("sets.conflict") : !editor.loaded ? t("sets.loading") : undefined,
    save: () => perform(async () => { await save(); setNotice(t("sets.saved")); }), changeDraft,
    uploadFiles, analyze, action, selectSet, resolveWrite, clearAssets,
    planActions: { perform, saveDraft: save, adopt, applyStatus },
    removeAsset: (assetId: string) => perform(async () => {
      if (locked || pending || conflict) return;
      const record = await save(); adopt(await api.removeImageSetAsset(record, assetId));
    }),
    retryUpload: (index?: number) => {
      if (!failedUpload) return;
      if (index === undefined) { uploadFiles(failedUpload.files, failedUpload.replace, null); return; }
      const file = failedUpload.files[index];
      if (!file) return;
      const others = failedUpload.files.filter((_file, position) => position !== index);
      uploadFiles([file], failedUpload.replace, others.length ? { files: others, replace: failedUpload.replace,
        issues: failedUpload.issues.filter((issue) => issue.file !== file) } : null);
    },
    discardUpload: (index?: number) => {
      if (inFlight.current || pending) return;
      setFailedUpload((current) => {
        if (index === undefined || !current) return null;
        const file = current.files[index];
        const files = current.files.filter((_file, position) => position !== index);
        return files.length ? { ...current, files, issues: current.issues.filter((issue) => issue.file !== file) } : null;
      });
    },
    reloadDraft: () => perform(async () => { if (id) adopt(await api.getImageSet(id)); }),
    refresh: () => { void detailQuery.refetch(); void statusQuery.refetch();
      void queryClient.invalidateQueries({ queryKey: ["image-set-plan", id] }); },
  };
}
