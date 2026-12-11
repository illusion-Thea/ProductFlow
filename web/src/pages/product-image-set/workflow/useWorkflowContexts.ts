import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "../../../lib/api";
import type { ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";

export interface WorkflowContextList {
  rows: ImageSetWorkflowContext[];
  loaded: boolean;
  loading: boolean;
  error: Error | null;
  hasMore: boolean;
  loadMore: () => void;
  refresh: () => void;
}

export function useWorkflowContexts(rootId: string | null): WorkflowContextList {
  const query = useInfiniteQuery({ queryKey: ["image-set-workflow-contexts", rootId], initialPageParam: 0,
    queryFn: ({ pageParam }) => api.listImageSetWorkflowContexts(rootId!, pageParam), enabled: Boolean(rootId),
    getNextPageParam: (last, pages) => last.length === 20 ? pages.length * 20 : undefined, retry: false });
  return { rows: query.data?.pages.flat() ?? [], loaded: query.isSuccess, loading: query.isFetching,
    error: query.error, hasMore: query.hasNextPage,
    loadMore: () => { void query.fetchNextPage(); }, refresh: () => { void query.refetch(); } };
}
