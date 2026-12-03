import { useState } from "react";
import { Alert, Button, Modal, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetGeneration, ImageSetGenerationItem } from "../../lib/types";
import { SlotEditor } from "./SlotWorkspace";
import { readSlotDraft, slotDraftKey, slotDraftState, type SlotDraft } from "./slotDraft";
import type { useImageSet } from "./useImageSet";

export function GenerationSlotEditor({ round, item, composite, index, count, state, onAccepted, onPrevious, onNext }: {
  round: ImageSetGeneration; item: ImageSetGenerationItem; index: number; count: number;
  composite?: ImageSetComposite | null;
  state: ReturnType<typeof useImageSet>; onAccepted: (round: ImageSetGeneration) => void;
  onPrevious: () => void; onNext: () => void;
}) {
  const { t } = useI18n();
  const [modal, context] = Modal.useModal();
  const key = slotDraftKey(round.image_set_id, round.id, item.id);
  const [cached, setCached] = useState(() => {
    try { return { draft: readSlotDraft(sessionStorage.getItem(key)), error: false }; }
    catch { return { draft: null, error: true }; }
  });
  const current = { version: item.row_version ?? 1, copy: item.copy, prompt: item.prompt };
  const { dirty, conflict, input } = slotDraftState(cached.draft, current);
  const readOnly = Boolean(item.operation || round.cancel_requested);
  const disabled = state.busy || state.pending || state.locked || cached.error;
  function store(draft: SlotDraft | null) {
    try {
      if (draft) sessionStorage.setItem(key, JSON.stringify(draft));
      else sessionStorage.removeItem(key);
      setCached({ draft, error: false });
    } catch { setCached({ draft, error: true }); }
  }
  async function submit(confirm: boolean) {
    if (disabled || conflict || readOnly) return;
    let acknowledge = false;
    if (confirm && round.has_uncertain_request) {
      acknowledge = Boolean(await modal.confirm({ title: t("sets.duplicateTitle"), content: t("sets.generation.unknownRetry"),
        okText: t("sets.duplicateConfirm"), cancelText: t("sets.cancel") }));
      if (!acknowledge) return;
    }
    state.planActions.perform(async () => {
      let version = current.version;
      if (dirty) {
        const saved = await api.saveImageSetSlot(round, item.id, input.version, input.copy, input.prompt);
        version = saved.items.find((entry) => entry.id === item.id)!.row_version!;
        onAccepted(saved); store(null);
      }
      if (confirm) {
        const accepted = await api.confirmImageSetSlot(round, item.id, version, acknowledge);
        onAccepted(accepted); store(null);
      }
    });
  }
  return <SlotEditor title={`${t(`sets.kind.${item.kind}`)} ${item.number}`} index={index} count={count}
    copy={readOnly ? composite?.copy ?? item.copy : input.copy} prompt={readOnly ? composite?.prompt ?? item.prompt : input.prompt}
    disabled={disabled} readOnly={readOnly} busy={state.busy} confirmDisabled={conflict} saveDisabled={conflict}
    onCopy={(copy) => store({ ...input, copy })} onPrompt={(prompt) => store({ ...input, prompt })}
    onSave={() => void submit(false)} onConfirm={() => void submit(true)} onPrevious={onPrevious} onNext={onNext}>
    {context}
    <Typography.Text type="secondary">{t("sets.slot.language", { language: t(`sets.language.${composite?.language ?? round.language}`) })}</Typography.Text>
    {readOnly ? <Typography.Text type="secondary">{t(round.cancel_requested ? "sets.slot.cancelled" : "sets.slot.accepted")}</Typography.Text>
      : <Typography.Text type="secondary">{t("sets.slot.frozen")}</Typography.Text>}
    {dirty && !readOnly && <Typography.Text type="secondary">{t("sets.unsaved")}</Typography.Text>}
    {(conflict || cached.error) && !readOnly && <Alert type="warning" title={t(cached.error ? "sets.slot.cacheError" : "sets.slot.conflict")}
      action={<Button disabled={state.busy || state.pending} onClick={async () => {
        if (await modal.confirm({ title: t("sets.discardDraftTitle"), content: t("sets.discardDraftBody"),
          okText: t("sets.slot.reload"), cancelText: t("sets.cancel") })) store(null);
      }}>{t("sets.slot.reload")}</Button>} />}
  </SlotEditor>;
}
