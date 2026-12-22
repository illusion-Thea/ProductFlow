import { useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Dropdown, Empty, Flex, Modal, Select, Spin, Tag, Typography, theme } from "antd";
import { Ellipsis, Layers } from "lucide-react";
import { api } from "../../lib/api";
import { compositionPointerKey, revisionPointerKey } from "../../lib/imageSetGenerationContracts";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetCompositionDraft, ImageSetFeedback, ImageSetGenerationAction, ImageSetImageOperation, ImageSetRevisionDraft } from "../../lib/types";
import { CompositionDrawer } from "./CompositionDrawer";
import { GenerationCard } from "./GenerationCard";
import { GenerationHistory } from "./GenerationHistory";
import { ResultAuditDrawer } from "./ResultAuditDrawer";
import { RevisionDrawer } from "./RevisionDrawer";
import { ImageStage, ImageWorkbench, SlotTile } from "./ImageWorkbench";
import { GenerationSlotEditor } from "./GenerationSlotEditor";
import { ResultInspector } from "./ResultInspector";
import { useImageSetExports } from "./useImageSetExports";
import { KINDS } from "./model";
import { operationInFlight, operationLabel } from "./generationState";
import type { useImageSet } from "./useImageSet";
import type { useImageSetGeneration } from "./useImageSetGeneration";

interface Props { state: ReturnType<typeof useImageSet>; generation: ReturnType<typeof useImageSetGeneration>; onDemo: () => void; onNextDraft: () => void; onPlanHistory: () => void; workflowEntry?: ReactNode }
export function GenerationPanel({ state, generation, onDemo, onNextDraft, onPlanHistory, workflowEntry }: Props) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const [slotSelections, setSlotSelections] = useState<Record<string, string>>({});
  const [modal, context] = Modal.useModal();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Record<string, string | undefined>>({});
  const [history, setHistory] = useState<{ itemId: string; positionId: string } | null>(null);
  const [editing, setEditing] = useState<{ composite: ImageSetComposite; draft: ImageSetCompositionDraft } | null>(null);
  const [revision, setRevision] = useState<ImageSetRevisionDraft | null>(null);
  const [audit, setAudit] = useState<ImageSetComposite | null>(null);
  const [editorRequest, setEditorRequest] = useState(0);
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
  const slotIndex = Math.max(0, items.findIndex((item) => slotSelections[round?.id ?? ""]
    ? item.id === slotSelections[round?.id ?? ""] : `${item.kind}-${item.number}` === generation.confirmedPositionKey));
  const slot = items[slotIndex];
  const selectSlot = (id: string) => { if (round) setSlotSelections((current) => ({ ...current, [round.id]: id })); };
  const selectedId = slot ? selected[slot.id] : undefined;
  const version = useQuery({ queryKey: ["image-set-composite", state.id, selectedId],
    enabled: Boolean(selectedId && selectedId !== slot?.composite?.id && selectedId !== slot?.current_composite?.id),
    queryFn: () => api.getImageSetComposite(state.id!, selectedId!), retry: false });
  const composite = selectedId ? selectedId === slot?.composite?.id ? slot.composite
    : selectedId === slot?.current_composite?.id ? slot.current_composite : version.data : slot?.current_composite ?? slot?.composite;
  const exports = useImageSetExports(state, composite);
  const openExport = (source: ImageSetComposite) => { exports.openFor(source.id); setEditorRequest((value) => value + 1); };
  return <>
    {context}
    <ImageWorkbench count={items.length} editorRequest={editorRequest}
      editorTitle={composite ? t("sets.export.inspector") : undefined} toolbar={<>
      {round && <Typography.Text type="secondary" className="set-workbench-progress">
        {t("sets.workspace.progress", { ready: items.filter((item) => item.composite).length, count: items.length })}</Typography.Text>}
      {!!generation.rounds.length && <Select aria-label={t("sets.generation.title")} value={generation.roundId}
        className="set-round-select" onChange={generation.select}
        options={generation.rounds.map((entry) => ({ value: entry.id,
          label: `${new Date(entry.created_at).toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" })} · ${t(`sets.generation.${entry.state}`)}` }))} />}
      <Flex gap="small" className="set-workbench-end">
        {workflowEntry}
        <Button onClick={onNextDraft}>{t("sets.slot.nextDraft")}</Button>
        <Button icon={<Layers size={16} aria-hidden />} onClick={onPlanHistory}>{t("sets.workspace.versions")}</Button>
        <Dropdown trigger={["click"]} menu={{ items: [
          { key: "refresh", label: t("sets.generation.refresh"), onClick: generation.refresh },
          { key: "demo", label: t("sets.demo"), onClick: onDemo },
          ...(generation.hasMore ? [{ key: "more", label: t("sets.generation.more"), disabled: generation.fetchingMore, onClick: generation.more }] : []),
          ...(round && !round.cancel_requested && (round.state === "active" || items.some((item) => operationInFlight(item.operation))) ? [
            { key: "cancel", label: t("sets.generation.cancel"), danger: true, disabled, onClick: async () => {
              if (await modal.confirm({ title: t("sets.generation.cancelTitle"), content: t("sets.generation.cancelBody"),
                okText: t("sets.generation.cancel"), cancelText: t("sets.cancel") })) generation.cancel();
            } },
          ] : []),
        ] }}><Button aria-label={t("sets.workspace.moreRound")} icon={<Ellipsis size={18} aria-hidden />} /></Dropdown>
      </Flex>
    </>} notices={<>
      {generation.error && <Alert type="error" showIcon title={t("sets.generation.loadFailed")} />}
      {state.error && <Alert type="error" showIcon title={state.error} role="alert" />}
      {state.pending && <Alert type="warning" showIcon title={t("sets.pendingWrite")} description={
        <Button onClick={state.resolveWrite} loading={state.busy}>{t("sets.resolveWrite")}</Button>} />}
    </>} stage={round && slot ? slot.operation ? <GenerationCard key={slot.id} item={slot}
      composite={composite} loading={version.isLoading} loadError={Boolean(version.error)}
      disabled={disabled} cancelled={round.cancel_requested} onEdit={edit}
      exports={exports} onExport={() => { if (composite) openExport(composite); }}
      onRevise={revise} onFeedback={feedback} onAudit={setAudit} onCurrent={(compositeId) => {
        if (!disabled) state.planActions.perform(async () => {
          try { await api.selectImageSetComposite(round.image_set_id, round.id, slot.id, slot.selection_version, compositeId); }
          finally { generation.refresh(); }
        });
      }}
      onSelect={(compositeId) => setSelected((current) => ({ ...current, [slot.id]: compositeId }))}
      onHistory={() => setHistory({ itemId: slot.item_id, positionId: slot.id })}
      onAction={(operation, name) => void action(operation, name)} />
      : <ImageStage key={slot.id} title={`${t(`sets.kind.${slot.kind}`)} ${slot.number}`}
        width={slot.width} height={slot.height}
        status={<Tag>{t(round.cancel_requested ? "sets.generation.cancelled" : "sets.slot.pending")}</Tag>}
        hint={t(round.cancel_requested ? "sets.slot.cancelled" : "sets.workspace.pending")} />
      : <div className="set-workbench-empty">{generation.loading ? <Spin /> : <Empty description={t("sets.generation.empty")} />}</div>}
      slots={(openEditor) => items.map((item) => {
        const image = item.current_composite ?? item.composite;
        const attention = item.operation && item.operation.state !== "succeeded";
        return <SlotTile key={item.id} title={`${t(`sets.kind.${item.kind}`)} ${item.number}`} selected={slot?.id === item.id}
          image={image ? api.toApiUrl(image.preview_url) : undefined}
          status={t(attention ? operationLabel(item.operation!) : image ? "sets.workspace.generated" : item.operation ? operationLabel(item.operation)
            : round?.cancel_requested ? "sets.generation.cancelled" : "sets.slot.pending")}
          color={operationInFlight(item.operation) ? token.colorPrimary : attention ? token.colorWarning
            : image ? token.colorSuccess : undefined}
          onClick={() => { selectSlot(item.id); openEditor(); }} />;
      })}
      editor={round && slot && (composite ? <ResultInspector key={composite.id} composite={composite} exports={exports}
        title={`${t(`sets.kind.${slot.kind}`)} ${slot.number}`} index={slotIndex} count={items.length}
        disabled={disabled || operationInFlight(slot.operation)} onEdit={() => revise(composite)}
        onEditCopy={composite.render_mode !== "native" && !round.cancel_requested && composite.generation_id === slot.composite?.generation_id
          ? () => edit(composite) : undefined}
        onPrevious={() => selectSlot(items[slotIndex - 1].id)} onNext={() => selectSlot(items[slotIndex + 1].id)} />
        : <GenerationSlotEditor key={`${round.id}:${slot.id}`} round={round} item={slot} composite={composite}
        index={slotIndex} count={items.length} state={state} onAccepted={generation.accept}
        onPrevious={() => selectSlot(items[slotIndex - 1].id)} onNext={() => selectSlot(items[slotIndex + 1].id)} />)} />
    {history && state.id && <GenerationHistory id={state.id} itemId={history.itemId} roundId={round?.id} disabled={disabled}
      onExport={(source) => {
        queryClient.setQueryData(["image-set-composite", state.id, source.id], source);
        setSelected((current) => ({ ...current, [history.positionId]: source.id }));
        setHistory(null); openExport(source);
      }}
      onSelectRound={(composite) => {
        setSelected((current) => ({ ...current, [composite.generation_item_id]: composite.id }));
        setSlotSelections((current) => ({ ...current, [composite.generation_id]: composite.generation_item_id }));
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
  </>;
}
