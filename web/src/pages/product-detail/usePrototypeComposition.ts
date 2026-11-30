import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { CompositionDraft, CompositionDraftInput, CompositionParameters, CopyPayloadV2, PrototypeTask } from "../../lib/types";

type Command = { action: "create"; itemId: string; input: CompositionDraftInput }
  | { action: "save"; draft: CompositionDraft; copy: CopyPayloadV2; parameters: CompositionParameters }
  | { action: "preflight" | "confirm"; draft: CompositionDraft };

export function usePrototypeComposition(task: PrototypeTask, refresh: () => Promise<void>) {
  const [draftId, setDraftId] = useState("");
  const mutation = useMutation({ mutationFn: async (command: Command) => {
    if (command.action === "create") {
      const draft = await api.createCompositionDraft(task, command.itemId, command.input);
      setDraftId(draft.id);
      return draft;
    }
    if (command.action === "save") return api.saveCompositionDraft(command.draft, command.copy, command.parameters);
    if (command.action === "preflight") return api.preflightComposition(command.draft);
    return api.confirmComposition(task, command.draft);
  }, onSuccess: refresh, onError: () => { void refresh(); }, retry: false });
  return { mutation, draftId, setDraftId };
}
