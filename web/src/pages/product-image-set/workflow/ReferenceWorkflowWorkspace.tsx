import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Empty, Flex, Modal, Select, Tag } from "antd";
import { api } from "../../../lib/api";
import { useI18n } from "../../../lib/preferences";
import type { ImageSetDetail, ImageSetGenerationStatus } from "../../../lib/types";
import type { ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import { ImageWorkbench, SlotTile } from "../ImageWorkbench";
import { SlotWorkflowPanel } from "./SlotWorkflowPanel";
import { shouldPollWorkflow } from "./workflowState";
import { workflowT as w } from "./messages";
import type { WorkflowContextList } from "./useWorkflowContexts";
import { useReferenceRound } from "./useReferenceRound";
import { useReferenceResults } from "./useReferenceResults";
import { ReferenceResultStage } from "./ReferenceResultStage";
import { operationLabel } from "../generationState";

export interface ReferenceWorkflowWorkspaceProps {
  shared: {
    id: string | null;
    revision?: number;
    initialSlots: ImageSetWorkflowContext["snapshot"]["items"];
    initialImage?: string;
    dirty: boolean;
    blocked: boolean;
  };
  preparation: {
    busy: boolean;
    blocked: boolean;
    saveSharedInputs: () => Promise<Pick<ImageSetDetail, "id" | "row_version">>;
    run: (work: () => Promise<void>) => void;
  };
  contexts: WorkflowContextList;
  enabled: boolean;
  onLegacy: () => void;
  activeGeneration?: ImageSetGenerationStatus | null;
}

export function ReferenceWorkflowWorkspace({ shared, preparation, onLegacy, enabled, contexts, activeGeneration }: ReferenceWorkflowWorkspaceProps) {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const contextKey = `productflow.workflow.context:${shared.id}`;
  const [contextId, setContextId] = useState<string | null>(() => sessionStorage.getItem(contextKey));
  const rows = contexts.rows;
  const listed = rows.find((row) => row.id === contextId);
  const chosen = useQuery({ queryKey: ["image-set-workflow-context", shared.id, contextId],
    queryFn: () => api.getImageSetWorkflowContext(shared.id!, contextId!), enabled: Boolean(shared.id && contextId && !listed), retry: false });
  const context = contextId ? listed ?? chosen.data
    : rows.find((row) => row.snapshot.source_draft_revision === shared.revision) ?? rows[0];
  const generation = useReferenceRound(context, activeGeneration);
  const [modal, modalContext] = Modal.useModal();
  const [roundError, setRoundError] = useState("");
  const [cancelling, setCancelling] = useState(false);
  useEffect(() => {
    if (!contextId && context) { setContextId(context.id); sessionStorage.setItem(contextKey, context.id); }
  }, [contextId, context, contextKey]);
  function selectContext(id: string) { setContextId(id); sessionStorage.setItem(contextKey, id); }
  const choices = context && !rows.some((row) => row.id === context.id) ? [context, ...rows] : rows;
  const sourceImage = context
    ? api.imageSetAssetPreviewUrl(context.set_id, context.snapshot.product_assets[0].asset_id)
    : !contextId && contexts.loaded && !rows.length ? shared.initialImage : undefined;
  const selectionKey = `productflow.workflow.slot:${shared.id}:${context?.id}`;
  useEffect(() => { if (context) setSelected(sessionStorage.getItem(selectionKey)); }, [context, selectionKey]);
  function selectSlot(id: string) {
    setSelected(id);
    if (context) sessionStorage.setItem(selectionKey, id);
  }
  const status = useQuery({ queryKey: ["image-set-workflow-status", shared.id, context?.id],
    queryFn: () => api.getImageSetWorkflowStatus(shared.id!, context!.id), enabled: Boolean(shared.id && context), retry: false,
    refetchInterval: (query) => query.state.error ? false : shouldPollWorkflow(query.state.data) ? 1000 : false });
  const revisions = useRef<Record<string, string>>({});
  useEffect(() => {
    if (!context || !status.data) return;
    for (const slot of status.data.items) {
      const id = `${context.id}:${slot.item_id}`;
      const version = `${slot.draft_row_version}:${slot.artifact_revision}`;
      if (revisions.current[id] && revisions.current[id] !== version) {
        void queryClient.invalidateQueries({ queryKey: ["image-set-slot-draft", shared.id, context.id, slot.item_id] });
        void queryClient.invalidateQueries({ queryKey: ["image-set-slot-prompts", shared.id, context.id, slot.item_id] });
      }
      revisions.current[id] = version;
    }
  }, [status.data, context, queryClient, shared.id]);
  const slots = context?.snapshot.items ?? shared.initialSlots;
  const index = Math.max(0, slots.findIndex((row) => row.item_id === selected));
  const current = slots[index];
  const results = useReferenceResults(shared.id ?? "", context?.id ?? "", current?.item_id ?? "",
    generation.round?.items.find((row) => row.item_id === current?.item_id));
  const stale = Boolean(context && context.snapshot.source_draft_revision !== shared.revision);
  const disabled = !enabled || shared.blocked || stale;
  const title = (slot: typeof slots[number]) => `${t(`sets.kind.${slot.kind}`)} ${slot.number}`;
  function prepare() {
    preparation.run(async () => {
      const root = await preparation.saveSharedInputs();
      const created = await api.createImageSetWorkflowContext(root.id, root.row_version);
      queryClient.setQueryData(["image-set-workflow-context", root.id, created.id], created);
      selectContext(created.id);
      await queryClient.invalidateQueries({ queryKey: ["image-set-workflow-contexts", root.id] });
    });
  }
  async function cancelRound() {
    const round = generation.round;
    if (!round || cancelling || !await modal.confirm({ title: w("cancelRoundTitle"), content: w("cancelRoundBody"), okText: w("continue"), cancelText: w("back") })) return;
    setCancelling(true); setRoundError("");
    try { generation.accept(await api.cancelImageSetGeneration(round)); }
    catch (error) { setRoundError(error instanceof Error ? error.message : w("generationFailed")); }
    finally { setCancelling(false); generation.refresh(); }
  }
  return <ImageWorkbench count={slots.length} editorTitle={w("title")} toolbar={<>
    {modalContext}
    <Tag>{w("entry")}</Tag><Flex gap="small" wrap className="set-workbench-end">
      {choices.length > 0 && <Select aria-label={w("contexts")} value={context?.id} style={{ minWidth: 230 }}
        onChange={selectContext} options={choices.map((row) => ({ value: row.id,
          label: w("draftNumber", { revision: row.snapshot.source_draft_revision, date: new Date(row.created_at).toLocaleString("zh-CN") }) }))} />}
      {contexts.hasMore && <Button onClick={contexts.loadMore} loading={contexts.loading}>{w("moreContexts")}</Button>}
      <Button onClick={prepare} loading={preparation.busy} disabled={!enabled || preparation.blocked}>{w("prepare")}</Button>
      <Button onClick={onLegacy}>{w("legacy")}</Button>
      {generation.round?.state === "active" && <Button onClick={() => void cancelRound()} loading={cancelling}
        disabled={shared.blocked}>{w("cancelRound")}</Button>}
    </Flex></>} notices={<>
      {(contexts.error || chosen.error || status.error) && <Alert type="error" title={w("loadFailed")} action={<Button onClick={() => {
        contexts.refresh(); if (contextId) void chosen.refetch(); if (context) void status.refetch();
      }}>{w("refresh")}</Button>} />}
      {!enabled && <Alert type="info" title={w("disabledHistory")} />}
      {(generation.error || roundError) && <Alert type="error" title={roundError || w("loadFailed")}
        action={<Button onClick={generation.refresh}>{w("refresh")}</Button>} />}
      {!context && <Alert type="info" title={w("prepareHint")} />}
      {(shared.dirty || stale) && <Alert type="warning" title={w(shared.dirty ? "sharedDirty" : "oldContext")} />}
    </>}
    slots={(openEditor) => slots.map((slot) => {
      const summary = status.data?.items.find((row) => row.item_id === slot.item_id);
      const position = generation.round?.items.find((row) => row.item_id === slot.item_id);
      return <SlotTile key={`${context?.id}:${slot.item_id}`} title={title(slot)} selected={slot.item_id === current.item_id}
        image={position?.current_composite?.preview_url ?? position?.composite?.preview_url ?? sourceImage}
        status={position?.operation ? t(operationLabel(position.operation)) : summary?.preparation
          ? w("preparationState", { state: w(summary.preparation.state) }) : w("imageNotSubmitted")}
        onClick={() => { selectSlot(slot.item_id); openEditor(); }} />;
    })}
    stage={current ? <ReferenceResultStage key={`${context?.id}:${current.item_id}`} results={results} title={title(current)}
      width={current.width} height={current.height} sourceImage={sourceImage}
      /> : <div className="set-workbench-empty"><Empty description={w("noSlots")} /></div>}
    editor={context && current ? <SlotWorkflowPanel key={`${context.id}:${current.item_id}`} context={context} itemId={current.item_id}
      viewed={results.output} revisionDisabled={!enabled || shared.blocked} title={title(current)} index={index} count={slots.length} disabled={disabled}
      round={generation.round} acceptGeneration={generation.accept} refreshGeneration={generation.refresh} generationLoading={generation.loading}
      slot={status.data?.items.find((row) => row.item_id === current.item_id)}
      onPrevious={() => selectSlot(slots[index - 1].item_id)} onNext={() => selectSlot(slots[index + 1].item_id)} />
      : <aside className="set-slot-editor"><Alert type="info" title={w("prepareHint")} /><Button type="primary" onClick={prepare}
        disabled={!enabled || preparation.busy || preparation.blocked}>{w("prepare")}</Button></aside>} />;
}
