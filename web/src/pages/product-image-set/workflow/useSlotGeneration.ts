import { useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../../lib/api";
import { isReferenceGenerationReceipt, referenceGenerationInput, type ReferenceGenerationPreflight } from "../../../lib/imageSetReferenceGeneration";
import type { ImageSetGeneration, ImageSetGenerationAction, ImageSetImageOperation } from "../../../lib/types";
import type { ImageSetSlotDraft, ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import { useWorkflowPending } from "./useWorkflowPending";
import { workflowT as w } from "./messages";

export function useSlotGeneration(context: ImageSetWorkflowContext, itemId: string, round: ImageSetGeneration | undefined,
  accept: (round: ImageSetGeneration) => void, refresh: () => void) {
  const scope = { rootId: context.set_id, contextId: context.id, itemId, group: "image" as const };
  const pending = useWorkflowPending(context.environment, scope);
  const key = `productflow.workflow.images:${context.environment}:${context.id}:${itemId}`;
  const available = context.snapshot.product_assets.map((a) => a.asset_id);
  const [selected, setSelected] = useState<string[]>(() => {
    try { const stored: unknown = JSON.parse(sessionStorage.getItem(key) ?? "null");
      if (Array.isArray(stored) && stored.includes(available[0]) && stored.every((id) => available.includes(id))) return stored;
    } catch { /* A corrupted selection cannot silently replace the required original. */ }
    return [available[0]];
  });
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  const mutation = useMutation({ mutationFn: (work: () => Promise<void>) => work(), retry: false,
    onError: (e) => setError(e instanceof Error && /[\u4e00-\u9fff]/.test(e.message) ? e.message : w("generationFailed")),
    onSettled: () => { inFlight.current = false; refresh(); } });
  async function perform(work: () => Promise<void>, resolving = false) {
    if (inFlight.current || pending.blocked && !resolving) return;
    inFlight.current = true; setError("");
    await mutation.mutateAsync(work);
  }
  return { selected, pending, error: error || pending.error, busy: mutation.isPending,
    select: (values: string[]) => { if (!inFlight.current) { setSelected(values); sessionStorage.setItem(key, JSON.stringify(values)); } },
    prepare: async (draft: ImageSetSlotDraft) => {
      let result: ReferenceGenerationPreflight | undefined;
      await perform(async () => { result = await api.preflightReferenceGeneration(context, itemId, referenceGenerationInput(draft, selected)); });
      return result;
    },
    confirm: async (draft: ImageSetSlotDraft, preview: ReferenceGenerationPreflight, acknowledge: boolean) => {
      await perform(async () => {
        const response = await api.confirmReferenceGeneration(context, itemId,
          { ...referenceGenerationInput(draft, selected), preflight_sha256: preview.input_sha256,
            acknowledge_possible_duplicate_charge: acknowledge }, !round);
        accept(response.generation);
      });
    },
    action: async (operation: ImageSetImageOperation, action: ImageSetGenerationAction, acknowledge = false) => {
      if (round) await perform(async () => accept(await api.imageSetGenerationAction(round, operation, action, acknowledge, scope)));
    },
    resolve: async (intentKey: string) => {
      await perform(async () => {
        const result = await api.resolveImageSetWrite(intentKey);
        if (result.status === "committed" && isReferenceGenerationReceipt(result.response, context.set_id, context.id, itemId, context.environment)) {
          accept(result.response.generation);
        }
      }, true);
    },
  };
}
