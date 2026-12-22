import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { ImageSetDetail, ImageSetGeneration, ImageSetGenerationAction, ImageSetImageOperation } from "../../lib/types";
import { generationArtifactsChanged, mergeGenerationStatus, roundNeedsPolling } from "./generationState";
import type { useImageSet } from "./useImageSet";

export function useImageSetGeneration(state: ReturnType<typeof useImageSet>, showDetails = true) {
  const queryClient = useQueryClient();
  const id = state.id;
  const [selections, setSelections] = useState<Record<string, string>>({});
  const [confirmedPositions, setConfirmedPositions] = useState<Record<string, string>>({});
  const active = useQuery({ queryKey: ["image-set-active-generation", id], enabled: Boolean(id), retry: false,
    queryFn: () => api.getActiveImageSetGeneration(id!), refetchOnWindowFocus: true,
    refetchInterval: (entry) => entry.state.error ? false : 2000 });
  const list = useInfiniteQuery({ queryKey: ["image-set-generations", id], enabled: Boolean(id), retry: false,
    refetchOnWindowFocus: true,
    initialPageParam: 0, queryFn: ({ pageParam }) => api.listImageSetGenerations(id!, pageParam),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined });
  const listed = list.data?.pages.flat() ?? [];
  const rounds = active.data && !listed.some((entry) => entry.id === active.data?.id) ? [...listed, active.data] : listed;
  const latestId = rounds[0]?.id;
  const roundId = id ? selections[id] ?? latestId : undefined;
  const query = useQuery({ queryKey: ["image-set-generation", id, roundId], retry: false,
    refetchOnWindowFocus: true,
    enabled: Boolean(showDetails && id && roundId), queryFn: () => api.getImageSetGeneration(id!, roundId!) });
  const status = useQuery({ queryKey: ["image-set-generation-status", id, roundId], retry: false, refetchOnWindowFocus: true,
    enabled: Boolean(showDetails && id && roundId && active.data?.id !== roundId), queryFn: () => api.getImageSetGenerationStatus(id!, roundId!),
    refetchInterval: (entry) => entry.state.error ? false : roundNeedsPolling(entry.state.data) ? 1500 : false });
  const progress = active.data && active.data.id === roundId ? active.data : status.data;
  const lastRefresh = useRef("");
  useEffect(() => {
    if (!showDetails || !generationArtifactsChanged(query.data, progress)) return;
    const key = `${id}:${roundId}:${progress?.status_version}`;
    if (lastRefresh.current === key) return;
    lastRefresh.current = key;
    void queryClient.invalidateQueries({ queryKey: ["image-set-generation", id, roundId] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-composites", id] });
  }, [id, roundId, query.data, progress, queryClient, showDetails]);
  const activeIdentity = active.data?.id ?? null;
  const observedActive = useRef<string | null>(null);
  useEffect(() => {
    if (active.data !== undefined && observedActive.current !== activeIdentity) {
      observedActive.current = activeIdentity;
      void queryClient.invalidateQueries({ queryKey: ["image-set-generations", id] });
      void queryClient.invalidateQueries({ queryKey: ["image-set-generation", id] });
      void queryClient.invalidateQueries({ queryKey: ["image-set-generation-status", id] });
    }
  }, [activeIdentity, active.data, queryClient, id]);

  function accept(round: ImageSetGeneration) {
    queryClient.setQueryData(["image-set-generation", round.image_set_id, round.id], round);
    void queryClient.invalidateQueries({ queryKey: ["image-set-generation-status", round.image_set_id, round.id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-generations", round.image_set_id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-composites", round.image_set_id] });
    void queryClient.invalidateQueries({ queryKey: ["image-set-active-generation", round.image_set_id] });
  }
  function refresh() {
    lastRefresh.current = "";
    for (const key of ["image-set-generation", "image-set-generation-status", "image-set-generations", "image-set-composites",
      "image-set-active-generation", "image-set-composite", "image-set-feedback-history", "image-set-selection-history"]) {
      void queryClient.invalidateQueries({ queryKey: [key, id] });
    }
  }
  const round = mergeGenerationStatus(query.data, progress);
  return {
    rounds, round, roundId, latestId, activeStatus: active.data, loading: list.isLoading || query.isLoading,
    confirmedPositionKey: roundId ? confirmedPositions[roundId] : undefined,
    error: list.error || query.error || status.error || active.error,
    canStart: Boolean(id && list.data && !list.error && !active.error && active.data === null),
    hasMore: list.hasNextPage, more: () => void list.fetchNextPage(), fetchingMore: list.isFetchingNextPage,
    select: (selected: string) => { if (id) setSelections((current) => ({ ...current, [id]: selected })); },
    refresh, accept,
    start: async (record: ImageSetDetail, planId: string, acknowledge: boolean, positionKey?: string) => {
      const accepted = await api.generateImageSet(record, planId, acknowledge, positionKey);
      accept(accepted);
      if (positionKey) setConfirmedPositions((current) => ({ ...current, [accepted.id]: positionKey }));
      setSelections((current) => ({ ...current, [record.id]: accepted.id }));
      state.planActions.adopt(await api.getImageSet(record.id));
    },
    cancel: () => { if (round) state.planActions.perform(async () => accept(await api.cancelImageSetGeneration(round))); },
    action: (operation: ImageSetImageOperation, action: ImageSetGenerationAction, acknowledge = false) => {
      if (round) state.planActions.perform(async () => accept(await api.imageSetGenerationAction(round, operation, action, acknowledge)));
    },
  };
}
