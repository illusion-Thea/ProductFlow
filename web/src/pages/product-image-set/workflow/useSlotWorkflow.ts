import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../../../lib/api";
import { executionErrorMessage } from "../../../lib/executionErrors";
import type { ImageSetReferenceAsset, ImageSetSlotDraft, ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import type { WorkflowAction, WorkflowOperationSummary } from "../../../lib/imageSetWorkflowExecutionTypes";
import type { ImageSetIntentScope } from "../../../lib/imageSetIntentScope";
import { isWorkflowDraft, isWorkflowReference } from "../../../lib/imageSetWorkflowContracts";
import { useI18n } from "../../../lib/preferences";
import { useWorkflowPending } from "./useWorkflowPending";
import { draftInput, restoreWorkflowDraft, workflowDraftKey, type WorkflowDraftInput } from "./workflowState";
import { workflowT as w } from "./messages";
import { clearWorkflowUpload, readWorkflowUpload, retainWorkflowUpload } from "./recoveredUpload";

export function useSlotWorkflow(context: ImageSetWorkflowContext, itemId: string) {
  const { t } = useI18n();
  const root = context.set_id;
  const queryClient = useQueryClient();
  const scope: ImageSetIntentScope = { rootId: root, contextId: context.id, itemId, group: "preparation" };
  const pending = useWorkflowPending(context.environment, scope);
  const key = ["image-set-slot-draft", root, context.id, itemId];
  const query = useQuery({ queryKey: key, queryFn: () => api.getImageSetSlotDraft(root, context.id, itemId), retry: false });
  const history = useInfiniteQuery({ queryKey: ["image-set-slot-prompts", root, context.id, itemId], initialPageParam: 0,
    queryFn: ({ pageParam }) => api.listImageSetSlotPrompts(root, context.id, itemId, pageParam),
    getNextPageParam: (last, pages) => last.length === 20 ? pages.length * 20 : undefined, retry: false });
  const [local, setLocal] = useState<WorkflowDraftInput | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const inFlight = useRef(false);
  const server = query.data;
  const storageKey = server ? workflowDraftKey(context.environment, root, context.id, itemId, server.id) : null;
  useEffect(() => {
    if (!server || !storageKey) return;
    if (!local) setLocal(restoreWorkflowDraft(sessionStorage.getItem(storageKey), server));
    else if (!local.dirty && local.baseVersion !== server.row_version) setLocal(draftInput(server));
  }, [server, storageKey, local]);
  const input = local ?? (server ? draftInput(server) : null);
  const conflict = Boolean(input?.dirty && server && input.baseVersion !== server.row_version);
  const reference = useQuery({ queryKey: ["image-set-reference", root, input?.referenceId],
    queryFn: () => api.getImageSetReference(root, input!.referenceId!), enabled: Boolean(input?.referenceId), retry: false });
  function remember(value: WorkflowDraftInput) {
    setLocal(value);
    if (storageKey) sessionStorage.setItem(storageKey, JSON.stringify(value));
  }
  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: key });
    void queryClient.invalidateQueries({ queryKey: ["image-set-workflow-status", root, context.id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-slot-prompts", root, context.id, itemId] });
  }
  function adopt(value: ImageSetSlotDraft) {
    queryClient.setQueryData(key, value);
    remember(draftInput(value));
    clearWorkflowUpload(context.environment, scope, value.reference_asset_id);
  }
  function keepReference(value: ImageSetReferenceAsset) {
    retainWorkflowUpload(value, scope);
    queryClient.setQueryData(["image-set-reference", root, value.id], value);
    if (input) remember({ ...input, referenceId: value.id, dirty: true });
  }
  const mutation = useMutation({ mutationFn: (work: () => Promise<void>) => work(), retry: false,
    onError: (failure) => {
      setError(failure instanceof Error && /[\u4e00-\u9fff]/.test(failure.message) ? failure.message : executionErrorMessage(failure, t));
      if (failure instanceof ApiError && failure.status === 409) invalidate();
    }, onSettled: () => { inFlight.current = false; invalidate(); } });
  function perform(work: () => Promise<void>, resolving = false) {
    if (inFlight.current || pending.blocked && !resolving) return;
    inFlight.current = true; setError(""); setNotice(""); mutation.mutate(work);
  }
  async function persist(value = input, base = server) {
    if (!value || !base) throw new Error(w("loadFailed"));
    const saved = await api.saveImageSetSlotDraft(root, context.id, itemId, { expected_draft_id: base.id,
      expected_row_version: value.baseVersion, reference_asset_id: value.referenceId, copy: value.copy, visual_prompt: value.prompt });
    adopt(saved);
    return saved;
  }
  const recoveredUpload = readWorkflowUpload(context.environment, scope);
  return { input, server, reference: reference.data, conflict, pending, busy: mutation.isPending,
    history: history.data?.pages.flat() ?? [], historyLoading: history.isFetching, historyError: history.error,
    moreHistory: history.hasNextPage, loadMoreHistory: () => { void history.fetchNextPage(); },
    refreshHistory: () => { void history.refetch(); },
    recoveredUpload: recoveredUpload?.id !== server?.reference_asset_id ? recoveredUpload : null,
    useUploaded: () => { if (recoveredUpload && !inFlight.current) keepReference(recoveredUpload); },
    error: error || pending.error || (query.error || reference.error ? w("loadFailed") : ""), notice,
    loading: !input, refresh: () => { void query.refetch(); void reference.refetch(); invalidate(); },
    change: (patch: Partial<Pick<WorkflowDraftInput, "copy" | "prompt" | "referenceId">>) => {
      if (input && !inFlight.current) { remember({ ...input, ...patch, dirty: true }); setNotice(""); }
    },
    save: () => perform(async () => { await persist(); setNotice(w("saved")); }),
    useServer: () => { if (server && !inFlight.current) adopt(server); },
    keepLocal: () => perform(async () => {
      if (input && server) { await persist({ ...input, baseVersion: server.row_version }); setNotice(w("saved")); }
    }),
    upload: (file: File | null) => {
      if (!file || !input) return;
      perform(async () => {
        const uploaded = await api.uploadImageSetReference(root, file, scope);
        keepReference(uploaded);
        await persist({ ...input, referenceId: uploaded.id, dirty: true });
        setNotice(w("saved"));
      });
    },
    analyze: (acknowledge = false) => perform(async () => {
      const saved = input?.dirty ? await persist() : server;
      if (!saved) throw new Error(w("loadFailed"));
      await api.submitImageSetReferenceAnalysis(root, context.id, itemId, { expected_draft_id: saved.id,
        expected_draft_version: saved.row_version, acknowledge_possible_duplicate_charge: acknowledge });
    }),
    selectCandidate: (versionId: string) => perform(async () => {
      if (!server || input?.dirty) throw new Error(w("saveBeforeSelect"));
      const saved = await api.changeImageSetReferencePlan(root, context.id, itemId, "prompt-selection", {
        expected_draft_id: server.id, expected_row_version: server.row_version, expected_input_sha256: server.input_sha256,
        prompt_version_id: versionId, acknowledge_warnings: false,
      });
      adopt(saved); setNotice(w("selected"));
    }),
    confirm: () => perform(async () => {
      if (!server?.selected_prompt_version_id || input?.dirty) throw new Error(w("saveBeforeConfirm"));
      const saved = await api.changeImageSetReferencePlan(root, context.id, itemId, "plan-confirmations", {
        expected_draft_id: server.id, expected_row_version: server.row_version, expected_input_sha256: server.input_sha256,
        prompt_version_id: server.selected_prompt_version_id, acknowledge_warnings: true,
      });
      adopt(saved); setNotice(w("confirmedNotice"));
    }),
    action: (operation: WorkflowOperationSummary, action: WorkflowAction, acknowledge = false) => perform(async () => {
      await api.actOnImageSetWorkflowOperation(root, operation.id, action, operation.row_version, acknowledge, "", scope);
    }),
    resolve: (intentKey: string) => perform(async () => {
      const outcome = await api.resolveImageSetWrite(intentKey);
      if (outcome.status === "committed") {
        const result = outcome.response;
        if (isWorkflowReference(result, root, context.environment)) { retainWorkflowUpload(result, scope); setNotice(w("uploadRecovered")); return; }
        // Recover only the server record. Preserve newer local edits and let CAS/conflict UI reconcile them.
        if (isWorkflowDraft(result, root, context.id, itemId, context.environment)) {
          if (input && input.draftId === result.id && input.copy === result.copy && input.prompt === result.visual_prompt
            && input.referenceId === result.reference_asset_id && result.row_version >= input.baseVersion) adopt(result);
          else queryClient.setQueryData(key, result);
        }
      }
      setNotice(w("recovered"));
    }, true),
  };
}
