import { Alert, Button, Checkbox, Flex, Input, Modal, Spin, Typography } from "antd";
import type { ImageSetComposite } from "../../../lib/types";
import type { ImageSetSlotDraft, ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import type { WorkflowSlotStatus } from "./workflowState";
import { PlanHistory } from "./PlanHistory";
import { RevisionResultActions } from "./RevisionResultActions";
import { ResultReviewPanel } from "./ResultReviewPanel";
import { appendReviewFeedback } from "./reviewFeedback";
import { useReferenceRevision } from "./useReferenceRevision";
import { workflowT as w } from "./messages";

export function ReviewStep({ context, itemId, viewed, slotDraft, slot, disabled, refresh }: {
  context: ImageSetWorkflowContext; itemId: string; viewed?: ImageSetComposite; slotDraft?: ImageSetSlotDraft;
  slot?: WorkflowSlotStatus; disabled: boolean; refresh: () => void;
}) {
  const revision = useReferenceRevision(context, itemId, slot?.artifact_revision, refresh);
  const [modal, modalContext] = Modal.useModal();
  const { server, input } = revision;
  const blocked = disabled || revision.busy || revision.pending.blocked || revision.conflict || revision.loading;
  const editingBlocked = blocked || Boolean(server?.accepted_operation_id);
  const run = (promise: Promise<unknown>) => { void promise.catch(() => undefined); };
  async function rewrite() {
    if (!slotDraft) return;
    const acknowledge = slot?.rewrite_admission?.requires_acknowledgement === true;
    if (acknowledge && !await modal.confirm({ title: w("organize"), content: w("retryBody"),
      okText: w("organize"), cancelText: w("back") })) return;
    run(revision.rewrite(slotDraft, acknowledge));
  }
  async function generate() {
    try {
      const preview = await revision.prepare();
      if (!preview?.preflight?.ready) return;
      const summary = preview.preflight.input_summary as { compiled_prompt: string; image_count: number; image_total_bytes: number; width: number; height: number };
      const accepted = await modal.confirm({ title: w("revisionConfirm"), okText: w("revisionGenerate"), cancelText: w("back"),
        content: <Flex vertical gap="small"><Typography.Paragraph>{w("revisionPaid")}</Typography.Paragraph>
          <Typography.Text strong>{w("revisionBase", { version: preview.source_composite.version_no })}</Typography.Text>
          {preview.creates_new_round && <Alert type="info" title={w("revisionNewRound")} />}
          {preview.has_uncertain_request && <Alert type="warning" title={w("retryBody")} />}
          {preview.is_mock && <Alert type="info" title={w("mock")} />}
          <Typography.Text>{summary.width} × {summary.height} · {preview.model}</Typography.Text>
          <Typography.Text>{w("revisionInputs", { count: summary.image_count, bytes: summary.image_total_bytes })}</Typography.Text>
          <Typography.Text strong>{w("compiledPrompt")}</Typography.Text>
          <Typography.Paragraph className="set-workflow-readonly">{summary.compiled_prompt}</Typography.Paragraph>
        </Flex> });
      if (accepted) await revision.confirm(preview, preview.has_uncertain_request);
    } catch { /* Keep the saved draft and unresolved receipt visible. */ }
  }
  return <Flex vertical gap="small" className="set-workflow-step">
    {modalContext}
    {viewed ? <><Typography.Text strong>{w("viewingVersion", { version: viewed.version_no })}</Typography.Text>
      <RevisionResultActions key={`feedback:${viewed.id}`} root={context.set_id} viewed={viewed} disabled={revision.busy} refresh={refresh} />
      <Button disabled={blocked} onClick={() => run(revision.begin(viewed))}>{w("useRevisionBase")}</Button>
      <ResultReviewPanel key={`review:${viewed.id}`} context={context} itemId={itemId} viewed={viewed} disabled={disabled}
        addDisabled={editingBlocked || !input || server?.source_composite.id !== viewed.id}
        onAdd={(report, indices) => {
          if (input && server?.source_composite.id === viewed.id) revision.change({ natural_language_feedback:
            appendReviewFeedback(input.natural_language_feedback ?? "", report, indices, viewed.version_no) });
        }} /></>
      : <Typography.Text type="secondary">{w("noResult")}</Typography.Text>}
    {revision.loading && <Spin />}
    {revision.error && <Alert type="error" title={revision.error} action={<Button onClick={revision.refresh}>{w("refresh")}</Button>} />}
    {[...revision.pending.rows, ...revision.imagePending.rows.filter((r) => !revision.pending.rows.some((p) => p.key === r.key))].map((intent) =>
      <Alert key={intent.key} type="warning" title={w("pending")} action={<Button loading={revision.busy} onClick={() => run(revision.resolve(intent.key))}>{w("resolve")}</Button>} />)}
    {server && input && <>
      <Alert type="info" title={w("revisionBase", { version: server.source_composite.version_no })} description={w("baseFixed")} />
      {server.accepted_operation_id && <Alert type="success" title={w("revisionAccepted")} />}
      {revision.conflict && <Alert type="warning" title={w("conflict")} description={<Flex vertical gap="small">
        <Button disabled={revision.busy} onClick={revision.useServer}>{w("useServer")}</Button>
        <Button disabled={disabled || revision.busy || revision.pending.blocked || Boolean(server.accepted_operation_id)} onClick={() => run(revision.save(true))}>{w("keepLocal")}</Button>
      </Flex>} />}
      <label><Typography.Text strong>{w("revisionFeedback")}</Typography.Text>
        <Input.TextArea aria-label={w("revisionFeedback")} autoSize={{ minRows: 3, maxRows: 8 }} value={input.natural_language_feedback}
          disabled={editingBlocked} onChange={(e) => revision.change({ natural_language_feedback: e.target.value })} /></label>
      <Button disabled={editingBlocked || !input.natural_language_feedback?.trim() || !slot?.rewrite_admission?.can_submit}
        loading={revision.busy} onClick={() => void rewrite()}>{w("organize")}</Button>
      <PlanHistory rows={revision.history} selectedId={server.selected_prompt_version_id} disabled={editingBlocked || input.dirty}
        onSelect={(id) => run(revision.select(id))} loading={revision.historyLoading} error={revision.historyError}
        more={revision.more} loadMore={revision.loadMore} refresh={revision.refresh} />
      <label><Typography.Text strong>{w("revisionPrompt")}</Typography.Text>
        <Input.TextArea aria-label={w("revisionPrompt")} value={input.prompt} autoSize={{ minRows: 4, maxRows: 12 }}
          disabled={editingBlocked} onChange={(e) => revision.change({ prompt: e.target.value })} /></label>
      <label><Typography.Text strong>{w("copy")}</Typography.Text>
        <Input.TextArea aria-label={w("revisionCopy")} value={input.copy ?? ""} autoSize={{ minRows: 2, maxRows: 6 }}
          disabled={editingBlocked} onChange={(e) => revision.change({ copy: e.target.value })} /></label>
      <Typography.Text type="secondary">{w("revisionPaid")}</Typography.Text>
      {server.assets.map((asset) => <Checkbox key={asset.id} checked={input.selected_asset_ids.includes(asset.id)}
        disabled={editingBlocked || asset.primary} onChange={(e) => revision.change({ selected_asset_ids: e.target.checked
          ? [...input.selected_asset_ids, asset.id] : input.selected_asset_ids.filter((id) => id !== asset.id) })}>
        {asset.primary ? w("primaryOriginal") : asset.name}</Checkbox>)}
      <Typography.Text type="secondary">{w("revisionLimit", { count: input.selected_asset_ids.length + 1, max: server.input_max_count })}</Typography.Text>
      {input.dirty && <Typography.Text type="warning">{w("unsaved")}</Typography.Text>}
      <Button disabled={editingBlocked || !input.dirty} onClick={() => run(revision.save())}>{w("saveRevision")}</Button>
      <Button type="primary" disabled={editingBlocked || revision.imagePending.blocked || !input.prompt.trim()
        || input.selected_asset_ids.length + 1 > server.input_max_count} onClick={() => void generate()}>{w("revisionGenerate")}</Button>
    </>}
  </Flex>;
}
