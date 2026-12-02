import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { ImageSetDetail, ImageSetGeneration, ImageSetGenerationAction, ImageSetImageOperation } from "../../lib/types";
import { generationArtifactsChanged, mergeGenerationStatus, roundNeedsPolling } from "./generationState";
import type { useImageSet } from "./useImageSet";

export function useImageSetGeneration(state: ReturnType<typeof useImageSet>) {
  const queryClient = useQueryClient();
  const id = state.id;
  const [selections, setSelections] = useState<Record<string, string>>({});
  const list = useInfiniteQuery({ queryKey: ["image-set-generations", id], enabled: Boolean(id), retry: false,
    initialPageParam: 0, queryFn: ({ pageParam }) => api.listImageSetGenerations(id!, pageParam),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined });
  const rounds = list.data?.pages.flat() ?? [];
  const latestId = rounds[0]?.id;
  const roundId = id ? selections[id] ?? latestId : undefined;
  const query = useQuery({ queryKey: ["image-set-generation", id, roundId], retry: false,
    enabled: Boolean(id && roundId), queryFn: () => api.getImageSetGeneration(id!, roundId!) });
  const status = useQuery({ queryKey: ["image-set-generation-status", id, roundId], retry: false,
    enabled: Boolean(id && roundId), queryFn: () => api.getImageSetGenerationStatus(id!, roundId!),
    refetchInterval: (entry) => entry.state.error ? false : roundNeedsPolling(entry.state.data) ? 1500 : false });
  // Keep watching the latest round even while the user inspects an older round.
  const latestStatus = useQuery({ queryKey: ["image-set-generation-status", id, latestId], retry: false,
    enabled: Boolean(id && latestId), queryFn: () => api.getImageSetGenerationStatus(id!, latestId!),
    refetchInterval: (entry) => entry.state.error ? false : roundNeedsPolling(entry.state.data) ? 1500 : false });
  const lastRefresh = useRef("");
  useEffect(() => {
    if (!generationArtifactsChanged(query.data, status.data)) return;
    const key = `${id}:${roundId}:${status.data?.status_version}`;
    if (lastRefresh.current === key) return;
    lastRefresh.current = key;
    void queryClient.invalidateQueries({ queryKey: ["image-set-generation", id, roundId] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-composites", id] });
  }, [id, roundId, query.data, status.data, queryClient]);
  const latestState = latestStatus.data?.state;
  const listedState = rounds[0]?.state;
  useEffect(() => {
    if (latestState && listedState && latestState !== listedState) {
      void queryClient.invalidateQueries({ queryKey: ["image-set-generations", id] });
    }
  }, [latestState, listedState, queryClient, id]);

  function accept(round: ImageSetGeneration) {
    queryClient.setQueryData(["image-set-generation", round.image_set_id, round.id], round);
    void queryClient.invalidateQueries({ queryKey: ["image-set-generation-status", round.image_set_id, round.id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-generations", round.image_set_id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-composites", round.image_set_id] });
  }
  function refresh() {
    lastRefresh.current = "";
    for (const key of ["image-set-generation", "image-set-generation-status", "image-set-generations", "image-set-composites"]) {
      void queryClient.invalidateQueries({ queryKey: [key, id] });
    }
  }
  const round = mergeGenerationStatus(query.data, status.data);
  return {
    rounds, round, roundId, latestId, loading: list.isLoading || query.isLoading,
    error: list.error || query.error || status.error || latestStatus.error,
    canStart: Boolean(id && list.data && !list.error && (!latestId || latestStatus.data)
      && !rounds.some((entry) => entry.state === "active") && !roundNeedsPolling(latestStatus.data)),
    hasMore: list.hasNextPage, more: () => void list.fetchNextPage(), fetchingMore: list.isFetchingNextPage,
    select: (selected: string) => { if (id) setSelections((current) => ({ ...current, [id]: selected })); },
    refresh,
    start: async (record: ImageSetDetail, planId: string, acknowledge: boolean) => {
      const accepted = await api.generateImageSet(record, planId, acknowledge);
      accept(accepted);
      setSelections((current) => ({ ...current, [record.id]: accepted.id }));
      state.planActions.adopt(await api.getImageSet(record.id));
    },
    cancel: () => { if (round) state.planActions.perform(async () => accept(await api.cancelImageSetGeneration(round))); },
    action: (operation: ImageSetImageOperation, action: ImageSetGenerationAction, acknowledge = false) => {
      if (round) state.planActions.perform(async () => accept(await api.imageSetGenerationAction(round, operation, action, acknowledge)));
    },
  };
}
