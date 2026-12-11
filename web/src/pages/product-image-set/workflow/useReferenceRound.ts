import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../../lib/api";
import type { ImageSetGeneration, ImageSetGenerationStatus } from "../../../lib/types";
import type { ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import { generationArtifactsChanged, mergeGenerationStatus, roundNeedsPolling } from "../generationState";

export function useReferenceRound(context: ImageSetWorkflowContext | undefined, active?: ImageSetGenerationStatus | null) {
  const cache = useQueryClient();
  const root = context?.set_id;
  const pointer = useQuery({ queryKey: ["image-set-workflow-generation", root, context?.id],
    enabled: Boolean(context), queryFn: () => api.getReferenceGeneration(context!), retry: false, refetchOnWindowFocus: true });
  const current = active?.context_id === context?.id ? active : pointer.data;
  const id = current?.id;
  const detail = useQuery({ queryKey: ["image-set-generation", root, id], enabled: Boolean(root && id),
    queryFn: () => api.getImageSetGeneration(root!, id!), retry: false });
  const status = useQuery({ queryKey: ["image-set-generation-status", root, id], enabled: Boolean(id && active?.id !== id),
    queryFn: () => api.getImageSetGenerationStatus(root!, id!), retry: false,
    refetchInterval: (q) => q.state.error ? false : roundNeedsPolling(q.state.data) ? 1500 : false });
  const progress = active?.id === id ? active : status.data ?? pointer.data ?? undefined;
  const last = useRef("");
  useEffect(() => {
    if (!generationArtifactsChanged(detail.data, progress ?? undefined)) return;
    const revision = `${id}:${progress?.status_version}`;
    if (last.current === revision) return;
    last.current = revision;
    void cache.invalidateQueries({ queryKey: ["image-set-generation", root, id] });
    void cache.invalidateQueries({ queryKey: ["image-set-composites", root] });
  }, [cache, detail.data, id, progress, root]);
  useEffect(() => { if (context) void cache.invalidateQueries({ queryKey: ["image-set-workflow-generation", root, context.id] });
  }, [cache, context, root, active?.id]);
  function refresh() {
    for (const key of ["image-set-workflow-generation", "image-set-generation", "image-set-active-generation",
      "image-set-generation-status", "image-set-generations", "image-set-workflow-status", "image-set-composites"]) {
      void cache.invalidateQueries({ queryKey: [key, root] });
    }
  }
  function accept(round: ImageSetGeneration) {
    cache.setQueryData(["image-set-generation", round.image_set_id, round.id], round);
    refresh();
  }
  return { round: mergeGenerationStatus(detail.data, progress ?? undefined), accept, refresh,
    loading: pointer.isLoading || detail.isLoading, error: pointer.error || detail.error || status.error };
}
