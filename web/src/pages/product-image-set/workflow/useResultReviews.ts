import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../../lib/api";
import type { ImageSetComposite } from "../../../lib/types";
import type { ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import type { WorkflowAction } from "../../../lib/imageSetWorkflowExecutionTypes";
import { useWorkflowPending } from "./useWorkflowPending";
import { workflowT as w } from "./messages";

export function useResultReviews(context: ImageSetWorkflowContext, itemId: string, viewed: ImageSetComposite) {
  const root = context.set_id;
  const scope = { rootId: root, contextId: context.id, itemId, resourceId: viewed.id, group: "review" as const };
  const key = ["image-set-review-status", context.environment, root, context.id, itemId, viewed.id];
  const historyKey = ["image-set-reviews", context.environment, root, context.id, itemId, viewed.id];
  const cache = useQueryClient();
  const pending = useWorkflowPending(context.environment, scope);
  const status = useQuery({ queryKey: key, queryFn: () => api.getImageSetReviewStatus(context, itemId, viewed.id),
    retry: false, refetchInterval: 2000 });
  const history = useInfiniteQuery({ queryKey: historyKey, initialPageParam: 0,
    queryFn: ({ pageParam }) => api.listImageSetReviews(context, itemId, viewed.id, viewed.sha256, pageParam),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined, retry: false });
  useEffect(() => {
    void cache.invalidateQueries({ queryKey: ["image-set-reviews", context.environment, root, context.id, itemId, viewed.id] });
  }, [cache, root, context.environment, context.id, itemId, viewed.id, status.data?.artifact_revision]);
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  function refresh() {
    void cache.invalidateQueries({ queryKey: key });
    void cache.invalidateQueries({ queryKey: historyKey });
    void cache.invalidateQueries({ queryKey: ["image-set-workflow-status", root] });
  }
  const mutation = useMutation({ mutationFn: (work: () => Promise<unknown>) => work(), retry: false,
    onError: (e) => setError(e instanceof Error && /[\u4e00-\u9fff]/.test(e.message) ? e.message : w("reviewFailed")),
    onSettled: () => { inFlight.current = false; refresh(); } });
  async function perform(work: () => Promise<unknown>, resolving = false) {
    if (inFlight.current || pending.blocked && !resolving) return;
    inFlight.current = true; setError(""); await mutation.mutateAsync(work);
  }
  return { status: status.data, statusLoading: status.isLoading, historyLoading: history.isFetching,
    rows: history.data?.pages.flat() ?? [], historyError: history.error,
    error: error || pending.error || (status.error ? w("reviewStatusFailed") : ""), pending, busy: mutation.isPending,
    more: history.hasNextPage, loadMore: () => { void history.fetchNextPage(); }, refresh,
    submit: (acknowledge: boolean, includeReference: boolean) => perform(() =>
      api.submitImageSetResultReview(root, viewed.id, acknowledge, includeReference, scope)),
    action: (action: WorkflowAction, acknowledge: boolean) => perform(async () => {
      const operation = status.data?.operation;
      if (operation) await api.actOnImageSetWorkflowOperation(root, operation.id, action, operation.row_version, acknowledge, "", scope);
    }),
    resolve: (id: string) => perform(() => api.resolveImageSetWrite(id), true),
  };
}
