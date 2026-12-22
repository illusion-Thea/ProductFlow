import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../../lib/api";
import { isRevisionDraft } from "../../../lib/imageSetGenerationContracts";
import type { ImageSetComposite, ImageSetRevisionDraft, ImageSetRevisionInput } from "../../../lib/types";
import type { ImageSetSlotDraft, ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import { useWorkflowPending } from "./useWorkflowPending";
import { cacheRevision, recoverWorkflowRevision, restoreRevisionInput, revisionInput, workflowRevisionPointer,
  type RevisionInput } from "./revisionDraftState";
import { workflowT as w } from "./messages";

export function useReferenceRevision(context: ImageSetWorkflowContext, itemId: string, artifactRevision: number | undefined,
  refreshGeneration: () => void) {
  const root = context.set_id;
  const scope = { rootId: root, contextId: context.id, itemId, group: "preparation" as const };
  const imageScope = { ...scope, group: "image" as const };
  const pending = useWorkflowPending(context.environment, scope, "revision");
  const imagePending = useWorkflowPending(context.environment, imageScope, "revision");
  const pointer = workflowRevisionPointer(context.environment, root, context.id, itemId);
  const draftId = sessionStorage.getItem(pointer);
  const cache = useQueryClient();
  const key = ["image-set-revision", root, draftId];
  const query = useQuery({ queryKey: key, enabled: Boolean(draftId), retry: false,
    queryFn: async () => {
      const value = await api.getImageSetRevision(root, draftId!);
      if (!isRevisionDraft(value) || value.context_id !== context.id || value.item_id !== itemId) throw new Error(w("revisionMismatch"));
      return value;
    } });
  const history = useInfiniteQuery({ queryKey: ["image-set-revision-prompts", root, draftId], initialPageParam: 0,
    queryFn: ({ pageParam }) => api.listImageSetRevisionPrompts(root, draftId!, pageParam), enabled: Boolean(draftId),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined, retry: false });
  const [local, setLocal] = useState<{ id: string; input: RevisionInput }>();
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  const server = query.data;
  const backup = (id: string) => `${pointer}:${id}`;
  const input = server ? local?.id === server.id && (local.input.dirty || local.input.baseVersion === server.row_version) ? local.input : restoreRevisionInput(sessionStorage.getItem(backup(server.id)), server) : undefined;
  const conflict = Boolean(input?.dirty && server && input.baseVersion !== server.row_version);
  useEffect(() => {
    void cache.invalidateQueries({ queryKey: ["image-set-revision-prompts", root, draftId] });
  }, [cache, root, draftId, artifactRevision]);
  function remember(id: string, value: RevisionInput) {
    setLocal({ id, input: value }); sessionStorage.setItem(backup(id), JSON.stringify(value));
  }
  function openDraft(value: ImageSetRevisionDraft) {
    sessionStorage.setItem(pointer, value.id);
    cacheRevision(cache, value);
  }
  function adopt(value: ImageSetRevisionDraft) {
    openDraft(value); remember(value.id, revisionInput(value));
  }
  function refresh() {
    for (const name of ["image-set-revision", "image-set-revision-prompts", "image-set-workflow-status"])
      void cache.invalidateQueries({ queryKey: [name, root] });
    refreshGeneration();
  }
  const mutation = useMutation({ mutationFn: (work: () => Promise<void>) => work(), retry: false,
    onError: (e) => setError(e instanceof Error && /[\u4e00-\u9fff]/.test(e.message) ? e.message : w("revisionFailed")),
    onSettled: () => { inFlight.current = false; refresh(); } });
  async function perform(work: () => Promise<void>, resolving = false) {
    if (inFlight.current || pending.blocked && !resolving) return;
    inFlight.current = true; setError(""); await mutation.mutateAsync(work);
  }
  async function persist(force = false) {
    if (!server || !input) throw new Error(w("loadFailed"));
    const saved = await api.saveImageSetRevision({ ...server, row_version: force ? server.row_version : input.baseVersion }, input, scope);
    adopt(saved); return saved;
  }
  return { server, input, conflict, pending, imagePending, busy: mutation.isPending, loading: query.isLoading,
    error: error || pending.error || imagePending.error || (query.error ? w("loadFailed") : ""),
    history: history.data?.pages.flat() ?? [], historyError: history.error, historyLoading: history.isFetching,
    more: history.hasNextPage, loadMore: () => { void history.fetchNextPage(); }, refresh,
    change: (patch: Partial<ImageSetRevisionInput>) => { if (server && input && !inFlight.current) remember(server.id, { ...input, ...patch, dirty: true }); },
    useServer: () => { if (server && !inFlight.current) adopt(server); },
    save: (force = false) => perform(async () => { await persist(force); }),
    begin: (source: ImageSetComposite) => perform(async () => { openDraft(await api.createImageSetRevision(root, source.id, scope)); }),
    rewrite: (slot: ImageSetSlotDraft, acknowledge: boolean) => perform(async () => {
      const saved = input?.dirty ? await persist() : server;
      if (!saved) return;
      await api.submitImageSetPromptRewrite(root, saved.id, { expected_draft_id: slot.id, expected_draft_version: slot.row_version,
        expected_revision_version: saved.row_version, acknowledge_possible_duplicate_charge: acknowledge }, scope);
    }),
    select: (id: string) => perform(async () => { if (server && !input?.dirty) adopt(await api.selectImageSetRevisionPrompt(server, id, scope)); }),
    prepare: async () => {
      let result: ImageSetRevisionDraft | undefined;
      await perform(async () => {
        const saved = input?.dirty ? await persist() : server;
        if (saved) { result = await api.preflightImageSetRevision(saved, scope); adopt(result); }
      });
      return result;
    },
    confirm: (draft: ImageSetRevisionDraft, acknowledge: boolean) => perform(async () => {
      if (imagePending.blocked) return;
      const accepted = await api.confirmImageSetRevision(draft, acknowledge, imageScope);
      adopt(accepted.draft);
    }),
    resolve: (id: string) => perform(async () => {
      const intent = api.pendingImageSetWrite(id);
      const result = await api.resolveImageSetWrite(id);
      if (result.status === "committed") {
        const value = result.response;
        const candidate = isRevisionDraft(value) ? value : value && typeof value === "object" && "draft" in value ? value.draft : null;
        if (intent && isRevisionDraft(candidate) && candidate.context_id === context.id && candidate.item_id === itemId) {
          const savedId = recoverWorkflowRevision(cache, intent, candidate);
          if (savedId) setLocal((previous) => previous?.id === savedId ? undefined : previous);
        }
      }
    }, true),
  };
}
