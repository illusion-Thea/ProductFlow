export interface SlotDraft { version: number; copy: string; prompt: string }
export const slotDraftKey = (root: string, round: string, item: string) => `productflow.image-set.slot:${root}:${round}:${item}`;
export function readSlotDraft(raw: string | null): SlotDraft | null {
  if (!raw) return null;
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object" || !("version" in value) || !("copy" in value) || !("prompt" in value)
    || typeof value.version !== "number" || !Number.isSafeInteger(value.version) || value.version < 1
    || typeof value.copy !== "string" || typeof value.prompt !== "string") throw new Error("invalid_slot_draft");
  return { version: value.version, copy: value.copy, prompt: value.prompt };
}
export function slotDraftState(draft: SlotDraft | null, current: SlotDraft) {
  const dirty = Boolean(draft && (draft.copy !== current.copy || draft.prompt !== current.prompt));
  return { dirty, conflict: Boolean(dirty && draft?.version !== current.version),
    input: dirty && draft ? draft : current };
}
