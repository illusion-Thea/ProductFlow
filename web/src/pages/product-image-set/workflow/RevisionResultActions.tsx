import { useState } from "react";
import { useMutation, useQuery, useQueryClient, type InfiniteData } from "@tanstack/react-query";
import { Alert, Button, Typography } from "antd";
import { api } from "../../../lib/api";
import type { ImageSetComposite, ImageSetFeedback } from "../../../lib/types";
import { ResultFeedbackActions } from "../ResultFeedbackActions";
import { ResultAuditDrawer } from "../ResultAuditDrawer";
import { workflowT as w } from "./messages";

export function RevisionResultActions({ root, viewed, disabled, refresh }: {
  root: string; viewed: ImageSetComposite; disabled: boolean; refresh: () => void;
}) {
  const cache = useQueryClient();
  const [audit, setAudit] = useState(false);
  const round = useQuery({ queryKey: ["image-set-generation", root, viewed.generation_id],
    queryFn: () => api.getImageSetGeneration(root, viewed.generation_id), retry: false });
  const position = round.data?.items.find((p) => p.id === viewed.generation_item_id);
  const mutation = useMutation({ mutationFn: (work: () => Promise<unknown>) => work(), retry: false,
    onSettled: () => { for (const key of ["image-set-composites", "image-set-composite", "image-set-feedback-history", "image-set-selection-history"])
      void cache.invalidateQueries({ queryKey: [key, root] }); refresh(); } });
  const feedback = (composite: ImageSetComposite, value: ImageSetFeedback) => mutation.mutate(async () => {
    const result = await api.setImageSetFeedback(root, composite, value);
    cache.setQueryData(["image-set-composite", root, composite.id], result.composite);
    cache.setQueriesData<InfiniteData<ImageSetComposite[]>>({ queryKey: ["image-set-composites", root] }, (data) => data
      ? { ...data, pages: data.pages.map((page) => page.map((row) => row.id === composite.id ? result.composite : row)) } : data);
    return result;
  });
  return <>
    {(mutation.error || round.error) && <Alert type="error" title={mutation.error instanceof Error ? mutation.error.message : w("loadFailed")}
      action={<Button onClick={() => { void round.refetch(); refresh(); }}>{w("refresh")}</Button>} />}
    {position?.current_composite && position.current_composite.id !== viewed.id && <Typography.Text type="secondary">
      {w("adoptedVersion", { version: position.current_composite.version_no })}</Typography.Text>}
    <ResultFeedbackActions composite={viewed} disabled={disabled || mutation.isPending} canSelect={Boolean(position)}
      current={position?.current_composite?.id === viewed.id} onFeedback={feedback} onHistory={() => setAudit(true)}
      onCurrent={(id) => { if (position) mutation.mutate(() => api.selectImageSetComposite(root, viewed.generation_id, position.id, position.selection_version, id)); }} />
    {audit && <ResultAuditDrawer id={root} composite={viewed} onClose={() => setAudit(false)} />}
  </>;
}
