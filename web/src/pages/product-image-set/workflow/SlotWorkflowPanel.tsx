import { useState } from "react";
import { Alert, Button, Flex, Modal, Spin, Steps, Typography, theme } from "antd";
import type { WorkflowAction } from "../../../lib/imageSetWorkflowExecutionTypes";
import type { ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import { useSlotWorkflow } from "./useSlotWorkflow";
import { retryAcknowledged, workflowProgress, needsManualPlanSave, type WorkflowSlotStatus, type WorkflowStep } from "./workflowState";
import { ReferenceStep } from "./ReferenceStep";
import { PlanStep } from "./PlanStep";
import { PlanHistory } from "./PlanHistory";
import { GenerateStep } from "./GenerateStep";
import { ReviewStep } from "./ReviewStep";
import { workflowT as w } from "./messages";
import { useSlotGeneration } from "./useSlotGeneration";
import type { ImageSetComposite, ImageSetGeneration, ImageSetGenerationAction } from "../../../lib/types";

export function SlotWorkflowPanel({ context, itemId, title, index, count, slot, disabled, onPrevious, onNext,
  round, acceptGeneration, refreshGeneration, generationLoading, viewed, revisionDisabled = disabled }: {
  viewed?: ImageSetComposite; revisionDisabled?: boolean;
  context: ImageSetWorkflowContext; itemId: string; title: string; index: number; count: number;
  slot?: WorkflowSlotStatus; disabled: boolean; onPrevious: () => void; onNext: () => void;
  round?: ImageSetGeneration; acceptGeneration: (round: ImageSetGeneration) => void; refreshGeneration: () => void; generationLoading: boolean;
}) {
  const { token } = theme.useToken();
  const state = useSlotWorkflow(context, itemId);
  const image = useSlotGeneration(context, itemId, round, acceptGeneration, refreshGeneration);
  const position = round?.items.find((row) => row.item_id === itemId);
  const [expanded, setExpanded] = useState<WorkflowStep | null>(null);
  const [modal, modalContext] = Modal.useModal();
  const progress = workflowProgress(state.server, slot, Boolean(viewed), state.history.some((row) => row.applicable));
  const current = expanded ?? progress;
  const blocked = disabled || state.busy || image.busy || state.pending.blocked || state.loading;
  const imageBlocked = blocked || image.pending.blocked || generationLoading || Boolean(state.input?.dirty)
    || Boolean(position?.operation) || Boolean(round?.cancel_requested);
  const operation = slot?.preparation;
  const labels = ["reference", "plan", "generate", "review"] as const;
  const actionLabels = { cancel: "cancel", retry: "retry", "close-wait": "closeWait", "resume-local": "resumeLocal", "end-local": "endLocal" } as const;
  async function primaryAction() {
    if (current === 2 && state.server) {
      try {
        const draft = state.server;
        const preview = await image.prepare(draft);
        if (!preview) return;
        const acknowledge = preview.has_uncertain_request;
        const ok = await modal.confirm({ title: w("generationConfirm"), okText: w("generateCurrent"), cancelText: w("back"),
          content: <Flex vertical gap="small"><Typography.Paragraph>{w("generationConfirmBody")}</Typography.Paragraph>
            {acknowledge && <Alert type="warning" title={w("retryBody")} />}
            {preview.is_mock && <Alert type="info" title={w("mock")} />}
            <Typography.Text>{preview.width} × {preview.height} · {preview.model}</Typography.Text>
            <Typography.Text>{w("imageSummary", { count: preview.image_count, bytes: preview.image_total_bytes })}</Typography.Text>
            <Typography.Text strong>{w("compiledPrompt")}</Typography.Text>
            <Typography.Paragraph className="set-workflow-readonly">{preview.compiled_prompt}</Typography.Paragraph>
          </Flex> });
        if (ok) await image.confirm(draft, preview, acknowledge);
      } catch { /* The scoped mutation keeps its error and any unresolved receipt visible. */ }
      return;
    }
    if (current === 0) {
      const acknowledge = slot?.preparation_admission.requires_acknowledgement === true;
      if (acknowledge && !await modal.confirm({ title: w("retryTitle"), content: w("retryBody"), okText: w("continue"), cancelText: w("back") })) return;
      state.analyze(acknowledge); return;
    }
    if (current !== 1) return;
    const ok = await modal.confirm({ title: w("confirmTitle"), okText: w("confirm"), cancelText: w("back"),
      content: <Flex vertical gap="small"><Typography.Paragraph>{w("confirmBody")}</Typography.Paragraph>
        {state.server?.plan_warnings?.map((warning) => <Alert key={warning} type="warning" title={warning} />)}
        <Typography.Text strong>{w("copy")}</Typography.Text><Typography.Paragraph className="set-workflow-readonly">{state.server?.copy || w("noCopy")}</Typography.Paragraph>
        <Typography.Text strong>{w("prompt")}</Typography.Text><Typography.Paragraph className="set-workflow-readonly">{state.server?.visual_prompt}</Typography.Paragraph>
      </Flex> });
    if (ok) state.confirm();
  }
  async function action(name: WorkflowAction) {
    if (!operation) return;
    const admission = operation.task === "prompt_rewrite" ? slot?.rewrite_admission : slot?.preparation_admission;
    const acknowledge = retryAcknowledged(name, operation.state, admission?.requires_acknowledgement);
    if (name === "retry" && !await modal.confirm({ title: w("retryTitle"), content: w("retryBody"), okText: w("continue"), cancelText: w("back") })) return;
    state.action(operation, name, acknowledge);
  }
  async function imageAction(name: ImageSetGenerationAction) {
    if (!position?.operation) return;
    const retryTitle = position.operation.state === "cancelled" ? "retryOriginal" : "retryTitle";
    if (name === "retry" && !await modal.confirm({ title: w(retryTitle), content: w("retryBody"), okText: w("continue"), cancelText: w("back") })) return;
    try { await image.action(position.operation, name, name === "retry" && (position.operation.state === "unknown" || round?.has_uncertain_request === true)); }
    catch { /* Display the scoped error. */ }
  }
  return <aside className="set-slot-editor set-workflow-panel" aria-label={w("title")}
    style={{ background: token.colorBgContainer, borderColor: token.colorBorderSecondary }}>
    {modalContext}
    <Flex justify="space-between" align="center" className="set-slot-editor-heading">
      <Typography.Text strong>{title}</Typography.Text><Typography.Text type="secondary">{index + 1} / {count}</Typography.Text>
    </Flex>
    <div className="set-slot-fields">
      {state.loading && <Spin description={w("loading")} />}
      {state.error && <Alert type="error" title={state.error} showIcon action={<Button size="small" onClick={state.refresh}>{w("refresh")}</Button>} />}
      {image.error && <Alert type="error" title={image.error} showIcon />}
      {image.pending.rows.map((intent) => <Alert key={intent.key}
        type="warning" title={w("pending")} action={<Button size="small" loading={image.busy}
          onClick={() => { void image.resolve(intent.key).catch(() => undefined); }}>{w("resolve")}</Button>} />)}
      {state.notice && <Alert type="success" title={state.notice} showIcon />}
      {state.recoveredUpload && <Alert type="info" title={w("uploadRecovered")} description={state.recoveredUpload.filename}
        action={<Button size="small" disabled={blocked} onClick={state.useUploaded}>{w("useUpload")}</Button>} />}
      {state.pending.rows.map((intent) => <Alert key={intent.key} type="warning" title={w("pending")}
        action={<Button size="small" loading={state.busy} onClick={() => state.resolve(intent.key)}>{w("resolve")}</Button>} />)}
      {state.conflict && <Alert type="warning" title={w("conflict")} description={<Flex vertical gap="small">
        <Button disabled={blocked} onClick={state.useServer}>{w("useServer")}</Button>
        <Button disabled={blocked} onClick={state.keepLocal}>{w("keepLocal")}</Button>
      </Flex>} />}
      {operation && <Alert type={operation.error ? "warning" : "info"} title={w(operation.state)} description={<>
        {operation.error && <p>{operation.error}</p>}
        {operation.is_mock && <p>{w("mock")}</p>}
        {operation.cost_state === "unconfirmed" && <p>{w("cost")}</p>}
        <Flex gap="small" wrap>{operation.allowed_actions.map((name) => <Button key={name} size="small"
          disabled={state.busy || state.pending.blocked} onClick={() => void action(name)}>{w(actionLabels[name])}</Button>)}</Flex>
      </>} />}
      <Steps orientation="vertical" size="small" current={current} onChange={(step) => setExpanded(step as WorkflowStep)} items={labels.map((label, step) => ({
        title: w(label), disabled: step > Math.max(progress, 1) && !(step === 2 && position?.operation) && !(step === 3 && viewed),
        status: step < progress ? "finish" : step === progress ? "process" : "wait",
        content: current === step && state.input ? step === 0 ? <ReferenceStep reference={state.reference} disabled={blocked}
          busy={state.busy} onFile={state.upload} onRemove={() => state.change({ referenceId: null })} />
          : step === 1 ? <PlanStep copy={state.input.copy} prompt={state.input.prompt} disabled={blocked || !state.input.referenceId}
            onCopy={(copy) => state.change({ copy })} onPrompt={(prompt) => state.change({ prompt })}
            history={<PlanHistory rows={state.history} selectedId={state.server?.selected_prompt_version_id}
              disabled={blocked || !state.input.referenceId || state.input.dirty} onSelect={state.selectCandidate} loading={state.historyLoading}
              error={state.historyError} more={state.moreHistory} loadMore={state.loadMoreHistory} refresh={state.refreshHistory} />} />
            : step === 2 ? <GenerateStep context={context} selected={image.selected} onSelect={image.select}
              disabled={blocked || image.pending.blocked} actionDisabled={state.busy || image.busy || state.pending.blocked || image.pending.blocked}
              operation={position?.operation} round={round} action={(name) => void imageAction(name)} /> : <ReviewStep context={context} itemId={itemId} viewed={viewed} slotDraft={state.server} slot={slot}
              disabled={revisionDisabled} refresh={refreshGeneration} /> : undefined,
      }))} />
      {state.input?.dirty && <Typography.Text type="secondary">{w("unsaved")}</Typography.Text>}
    </div>
    <div className="set-slot-controls">
      {current < 3 && <><Button disabled={blocked || state.conflict || !(state.input?.dirty || needsManualPlanSave(state.server))} onClick={state.save} loading={state.busy}>{w("save")}</Button>
      <Button type="primary" size="large" loading={state.busy || image.busy} disabled={blocked || state.conflict || current > 2
        || !state.input?.referenceId || (current === 0 ? !slot?.preparation_admission.can_submit
          : current === 2 ? imageBlocked || !state.server?.confirmed_prompt_version_id
            : Boolean(state.input?.dirty) || !state.server?.selected_prompt_version_id || Boolean(state.server.confirmed_prompt_version_id))}
        onClick={() => void primaryAction()}>
        {w(current === 0 ? "analyze" : current === 1 ? "confirm" : current === 2 ? "generateCurrent" : "organize")}
      </Button>
      </>}<Typography.Text type="secondary" className="set-confirm-hint">{w("noAuto")}</Typography.Text>
      <Flex justify="space-between"><Button disabled={index === 0} onClick={onPrevious}>{w("previous")}</Button>
        <Button disabled={index >= count - 1} onClick={onNext}>{w("next")}</Button></Flex>
    </div>
  </aside>;
}
