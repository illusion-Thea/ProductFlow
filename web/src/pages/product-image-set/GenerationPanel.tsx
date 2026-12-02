import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Empty, Flex, Modal, Progress, Select, Spin, Tag, Typography } from "antd";
import { api } from "../../lib/api";
import { compositionPointerKey, revisionPointerKey } from "../../lib/imageSetGenerationContracts";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetCompositionDraft, ImageSetFeedback, ImageSetGenerationAction, ImageSetImageOperation, ImageSetRevisionDraft } from "../../lib/types";
import { CompositionDrawer } from "./CompositionDrawer";
import { GenerationCard } from "./GenerationCard";
import { GenerationHistory } from "./GenerationHistory";
import { ResultAuditDrawer } from "./ResultAuditDrawer";
import { RevisionDrawer } from "./RevisionDrawer";
import { KINDS } from "./model";
import { operationInFlight } from "./generationState";
import type { useImageSet } from "./useImageSet";
import type { useImageSetGeneration } from "./useImageSetGeneration";

interface Props { state: ReturnType<typeof useImageSet>; generation: ReturnType<typeof useImageSetGeneration>; onDemo: () => void }
export function GenerationPanel({ state, generation, onDemo }: Props) {
  const { t } = useI18n();
  const [modal, context] = Modal.useModal();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Record<string, string | undefined>>({});
  const [history, setHistory] = useState<{ itemId: string; positionId: string } | null>(null);
  const [editing, setEditing] = useState<{ composite: ImageSetComposite; draft: ImageSetCompositionDraft } | null>(null);
  const [revision, setRevision] = useState<ImageSetRevisionDraft | null>(null);
  const [audit, setAudit] = useState<ImageSetComposite | null>(null);
  const round = generation.round;
  const disabled = state.busy || state.pending;
  function feedback(composite: ImageSetComposite, value: ImageSetFeedback) {
    if (disabled || !state.id) return;
    const rootId = state.id;
    state.planActions.perform(async () => {
      try {
        const result = await api.setImageSetFeedback(rootId, composite, value);
        queryClient.setQueryData(["image-set-composite", rootId, composite.id], result.composite);
      } finally { generation.refresh(); }
    });
  }
  function revise(composite: ImageSetComposite) {
    if (disabled || !state.id) return;
    const rootId = state.id;
    state.planActions.perform(async () => {
      const key = revisionPointerKey(rootId, composite.id);
      const draftId = sessionStorage.getItem(key);
      let draft = draftId ? await api.getImageSetRevision(rootId, draftId) : null;
      if (!draft || draft.accepted_operation_id) draft = await api.createImageSetRevision(rootId, composite.id);
      sessionStorage.setItem(key, draft.id);
      queryClient.setQueryData(["image-set-revision", rootId, draft.id], draft);
      setRevision(draft);
    });
  }
  function edit(composite: ImageSetComposite) {
    if (disabled || !state.id) return;
    const rootId = state.id;
    state.planActions.perform(async () => {
      const key = compositionPointerKey(rootId, composite.id);
      const draftId = sessionStorage.getItem(key);
      let draft = draftId ? await api.getImageSetComposition(rootId, draftId) : null;
      if (!draft || draft.accepted_operation_id) draft = await api.editImageSetComposite(rootId, composite.id);
      sessionStorage.setItem(key, draft.id);
      queryClient.setQueryData(["image-set-composition", rootId, draft.id], draft);
      setEditing({ composite, draft });
    });
  }
  async function action(operation: ImageSetImageOperation, name: ImageSetGenerationAction) {
    let acknowledge = false;
    if (name === "retry" && operation.kind === "image") {
      acknowledge = operation.state === "unknown";
      if (!await modal.confirm({ title: t("sets.generation.retryTitle"), okText: t("sets.generation.retry"), cancelText: t("sets.cancel"),
        content: <>{t("sets.generation.retryBody")}{acknowledge && <p>{t("sets.generation.unknownRetry")}</p>}</> })) return;
    } else if (name === "close-wait" || name === "cancel" || name === "end-local") {
      if (!await modal.confirm({ title: t(name === "close-wait" ? "sets.generation.closeWaitTitle" : "sets.generation.cancelTitle"),
        content: t(name === "close-wait" ? "sets.generation.closeWaitBody" : "sets.generation.cancelBody"),
        okText: t("sets.done"), cancelText: t("sets.cancel") })) return;
    }
    generation.action(operation, name, acknowledge);
  }
  const items = [...(round?.items ?? [])].sort((a, b) => KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind) || a.number - b.number);
  return <section className="set-results" aria-label={t("sets.results")}>
    {context}
    <Flex vertical gap="middle">
      <Flex justify="space-between" align="center" gap="small" wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>{t("sets.results")}</Typography.Title>
        <Flex gap="small"><Button onClick={generation.refresh}>{t("sets.generation.refresh")}</Button><Button onClick={onDemo}>{t("sets.demo")}</Button></Flex>
      </Flex>
      {generation.error && <Alert type="error" showIcon title={t("sets.generation.loadFailed")} />}
      {state.error && <Alert type="error" showIcon title={state.error} role="alert" />}
      {state.pending && <Alert type="warning" showIcon title={t("sets.pendingWrite")} description={
        <Button onClick={state.resolveWrite} loading={state.busy}>{t("sets.resolveWrite")}</Button>} />}
      {generation.loading && <Spin />}
      {!!generation.rounds.length && <Flex gap="small" wrap align="center">
        <Typography.Text>{t("sets.generation.title")}</Typography.Text>
        <Select aria-label={t("sets.generation.title")} value={generation.roundId} onChange={generation.select} style={{ minWidth: 280 }}
          options={generation.rounds.map((entry) => ({ value: entry.id,
            label: `${new Date(entry.created_at).toLocaleString("zh-CN")} · ${t(`sets.language.${entry.language}`)} · ${t(`sets.generation.${entry.state}`)}` }))} />
        {generation.hasMore && <Button loading={generation.fetchingMore} onClick={generation.more}>{t("sets.generation.more")}</Button>}
      </Flex>}
      {!round && !generation.loading && <Empty description={t("sets.generation.empty")} />}
      {round && <>
        <Flex gap="small" wrap align="center">
          <Tag>{t(`sets.generation.${round.state}`)}</Tag><Tag>{t(`sets.language.${round.language}`)}</Tag>
          {round.kind === "single_revision" && <Tag>{t("sets.revision.singleRound")}</Tag>}
          {!round.cancel_requested && (round.state === "active" || items.some((item) => operationInFlight(item.operation))) && <Button disabled={disabled} danger onClick={async () => {
            if (await modal.confirm({ title: t("sets.generation.cancelTitle"), content: t("sets.generation.cancelBody"),
              okText: t("sets.generation.cancel"), cancelText: t("sets.cancel") })) generation.cancel();
          }}>{t("sets.generation.cancel")}</Button>}
        </Flex>
        <Typography.Text>{t("sets.generation.progress", { ready: items.filter((item) => item.composite).length, count: items.length })}</Typography.Text>
        <Progress percent={Math.round(items.filter((item) => item.composite).length / Math.max(items.length, 1) * 100)} showInfo={false} />
        {round.state === "active" && <Alert type="info" showIcon title={t("sets.generation.nextDraft")} />}
        {round.cancel_requested && <Alert type="info" showIcon title={t("sets.generation.readOnly")} />}
        <div className="set-result-grid">{items.map((item) => <GenerationCard key={item.id} item={item} rootId={round.image_set_id}
          selected={selected[item.id]} disabled={disabled} cancelled={round.cancel_requested} onEdit={edit}
          onRevise={revise} onFeedback={feedback} onAudit={setAudit} onCurrent={(compositeId) => {
            if (!disabled) state.planActions.perform(async () => {
              try { await api.selectImageSetComposite(round.image_set_id, round.id, item.id, item.selection_version, compositeId); }
              finally { generation.refresh(); }
            });
          }}
          onSelect={(compositeId) => setSelected((current) => ({ ...current, [item.id]: compositeId }))}
          onHistory={() => setHistory({ itemId: item.item_id, positionId: item.id })} onAction={(operation, name) => void action(operation, name)} />)}</div>
      </>}
    </Flex>
    {history && state.id && <GenerationHistory id={state.id} itemId={history.itemId} roundId={round?.id} disabled={disabled}
      onSelectRound={(composite) => {
        setSelected((current) => ({ ...current, [composite.generation_item_id]: composite.id }));
        generation.select(composite.generation_id); setHistory(null);
      }}
      onFeedback={feedback} onAudit={setAudit} onClose={() => setHistory(null)} onSelect={(composite) => {
      queryClient.setQueryData(["image-set-composite", state.id, composite.id], composite);
      setSelected((current) => ({ ...current, [history.positionId]: composite.id })); setHistory(null);
    }} />}
    {editing && <CompositionDrawer key={editing.draft.id} state={state} draft={editing.draft} composite={editing.composite}
      onClose={() => setEditing(null)} onAccepted={generation.refresh} />}
    {revision && <RevisionDrawer key={revision.id} state={state} draft={revision} onClose={() => setRevision(null)}
      onAccepted={(roundId) => { generation.refresh(); generation.select(roundId); }} />}
    {audit && state.id && <ResultAuditDrawer key={audit.id} id={state.id} composite={audit} onClose={() => setAudit(null)} />}
  </section>;
}
