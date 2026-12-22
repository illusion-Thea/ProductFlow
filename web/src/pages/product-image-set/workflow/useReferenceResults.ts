import { useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "../../../lib/api";
import type { ImageSetGenerationItem } from "../../../lib/types";

export function useReferenceResults(root: string, contextId: string, itemId: string, position?: ImageSetGenerationItem) {
  const storageKey = `productflow.workflow.view:${root}:${contextId}:${itemId}`;
  const [selection, setSelection] = useState<{ key: string; id: string | null }>();
  const selected = selection?.key === storageKey ? selection.id : sessionStorage.getItem(storageKey);
  const history = useInfiniteQuery({ queryKey: ["image-set-composites", root, itemId, contextId], initialPageParam: 0,
    queryFn: ({ pageParam }) => api.listImageSetComposites(root, itemId, pageParam, contextId), enabled: Boolean(root && contextId && itemId),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined, retry: false });
  const rows = history.data?.pages.flat() ?? [];
  const exact = useQuery({ queryKey: ["image-set-composite", root, selected], enabled: Boolean(selected && !rows.some((r) => r.id === selected)),
    queryFn: () => api.getImageSetComposite(root, selected!), retry: false });
  const direct = exact.data?.context_id === contextId && exact.data.item_id === itemId ? exact.data : undefined;
  const choices = [...rows];
  for (const extra of [position?.composite, position?.current_composite, direct]) {
    if (!extra) continue;
    const index = choices.findIndex((r) => r.id === extra.id);
    if (index < 0) choices.push(extra);
    else if (extra.feedback_version > choices[index].feedback_version) choices[index] = extra;
  }
  choices.sort((a, b) => b.version_no - a.version_no);
  const output = selected ? choices.find((r) => r.id === selected) : choices[0];
  return { output, choices, selected, loading: history.isLoading || exact.isLoading,
    error: history.error || exact.error, more: history.hasNextPage,
    loadMore: () => { void history.fetchNextPage(); }, refresh: () => { void history.refetch(); if (selected) void exact.refetch(); },
    select: (id: string | null) => { setSelection({ key: storageKey, id });
      if (id) sessionStorage.setItem(storageKey, id); else sessionStorage.removeItem(storageKey); },
  };
}

export type ReferenceResults = ReturnType<typeof useReferenceResults>;
