import { useState } from "react";
import { Alert, Button, Checkbox, Collapse, Flex, Modal, Select, Spin, Tag, Typography } from "antd";
import type { ImageSetComposite } from "../../../lib/types";
import type { ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import type { ResultReview } from "../../../lib/imageSetReview";
import type { WorkflowAction } from "../../../lib/imageSetWorkflowExecutionTypes";
import { useResultReviews } from "./useResultReviews";
import { retryAcknowledged } from "./workflowState";
import { reviewCategoryKeys, reviewHistory } from "./reviewFeedback";
import { workflowT as w } from "./messages";

const actionLabels = { cancel: "cancel", retry: "retry", "close-wait": "closeWait", "resume-local": "resumeLocal", "end-local": "endLocal" } as const;
const statusKeys = { pass: "reviewPass", passed: "reviewPass", issue: "reviewIssue", unverifiable: "reviewUnverifiable" } as const;

export function ResultReviewPanel({ context, itemId, viewed, disabled, addDisabled, onAdd }: {
  context: ImageSetWorkflowContext; itemId: string; viewed: ImageSetComposite; disabled: boolean; addDisabled: boolean;
  onAdd: (report: ResultReview, indices: number[]) => void;
}) {
  const review = useResultReviews(context, itemId, viewed);
  const [modal, modalContext] = Modal.useModal();
  const [includeReference, setIncludeReference] = useState(false);
  const [chosen, setChosen] = useState<ResultReview>();
  const [selection, setSelection] = useState<{ id: string; indices: number[] }>();
  const [notice, setNotice] = useState("");
  const { options, report } = reviewHistory(review.rows, viewed, chosen);
  const selected = selection?.id === report?.id ? selection?.indices ?? [] : [];
  const status = review.status;
  const operation = status?.operation;
  const busy = review.busy || review.pending.blocked;
  async function submit() {
    if (!status?.admission.can_submit) return;
    const acknowledge = status.admission.requires_acknowledgement;
    if (acknowledge && !await modal.confirm({ title: w("reviewRun"), content: w("retryBody"),
      okText: w("continue"), cancelText: w("back") })) return;
    try { await review.submit(acknowledge, includeReference && status.reference_available); }
    catch { /* Keep the original receipt available for resolution. */ }
  }
  async function action(name: WorkflowAction) {
    if (name === "retry" && !await modal.confirm({ title: w("retryTitle"), content: w("retryBody"),
      okText: w("continue"), cancelText: w("back") })) return;
    try { await review.action(name, retryAcknowledged(name, operation?.state, status?.admission.requires_acknowledgement)); }
    catch { /* The scoped error leaves image actions available. */ }
  }
  return <Flex vertical gap="small" className="set-result-review" aria-label={w("reviewSection")}>
    {modalContext}
    <Typography.Text strong>{w("reviewVersion", { version: viewed.version_no })}</Typography.Text>
    <Typography.Text type="secondary">{w("reviewHint")}</Typography.Text>
    {review.statusLoading && <Spin />}
    {status?.model && <Typography.Text type="secondary">{w("reviewModel", { model: status.model })}</Typography.Text>}
    {status?.provider_error && <Alert type="warning" title={status.provider_error} />}
    {review.error && <Alert type="error" title={review.error} action={<Button onClick={review.refresh}>{w("refresh")}</Button>} />}
    {review.pending.rows.map((intent) => <Alert key={intent.key} type="warning" title={w("pending")}
      action={<Button loading={review.busy} onClick={() => { void review.resolve(intent.key).catch(() => undefined); }}>{w("resolve")}</Button>} />)}
    {status?.reference_available && <Checkbox checked={includeReference} disabled={disabled || busy}
      onChange={(event) => setIncludeReference(event.target.checked)}>{w("reviewReference")}</Checkbox>}
    <Button disabled={disabled || busy || !status?.admission.can_submit} loading={review.busy} onClick={() => void submit()}>
      {w(review.rows.length ? "reviewAgain" : "reviewRun")}</Button>
    {operation && <Alert type={operation.error ? "warning" : "info"} title={w(operation.state)} description={<Flex vertical gap="small">
      {operation.error && <Typography.Text>{operation.error}</Typography.Text>}
      {operation.is_mock && <Typography.Text>{w("mock")}</Typography.Text>}
      {operation.cost_state === "unconfirmed" && <Typography.Text>{w("cost")}</Typography.Text>}
      <Flex wrap gap="small">{operation.allowed_actions.map((name) => <Button key={name} size="small" disabled={busy}
        onClick={() => void action(name)}>{w(actionLabels[name])}</Button>)}</Flex>
    </Flex>} />}
    {review.historyError && <Alert type="error" title={w("reviewHistoryFailed")} action={<Button onClick={review.refresh}>{w("refresh")}</Button>} />}
    {review.historyLoading && <Spin />}
    {!review.historyLoading && !review.historyError && !report && <Typography.Text type="secondary">{w("reviewEmpty")}</Typography.Text>}
    {report && <>
      <Select aria-label={w("reviewHistory")} value={report.id} onChange={(id) => { setChosen(options.find((row) => row.id === id)); setNotice(""); }}
        options={options.map((row) => ({ value: row.id, label: `${new Date(row.created_at).toLocaleString("zh-CN")} · ${row.model}` }))} />
      {report.is_mock && <Alert type="info" title={w("mock")} />}
      {report.historical && <Alert type="info" title={w("reviewHistorical")} />}
      <Typography.Text type="secondary">{w("reviewRule", { rule: report.rules_version })}</Typography.Text>
      <Collapse size="small" defaultActiveKey={["files", "visual"]} items={[
        { key: "files", label: w("reviewFiles"), children: report.document.file_facts ? <Flex vertical gap="small">
          <Typography.Text>{w("reviewActualFile", { width: report.document.file_facts.width, height: report.document.file_facts.height,
            format: report.document.file_facts.format, bytes: report.document.file_facts.byte_size })}</Typography.Text>
          <Typography.Text>{w("reviewExpectedFile", { width: report.document.file_facts.expected_width,
            height: report.document.file_facts.expected_height, format: report.document.file_facts.expected_format || w("reviewNoFormat") })}</Typography.Text>
          <Tag color={report.document.file_facts.dimensions_match ? "success" : "warning"}>
            {w(report.document.file_facts.dimensions_match ? "reviewDimensionsMatch" : "reviewDimensionsDiffer")}</Tag>
          {report.document.file_facts.format_match === false && <Tag color="warning">{w("reviewFormatDiffer")}</Tag>}
        </Flex> : <Typography.Text>{w("reviewLegacyFiles")}</Typography.Text> },
        { key: "visual", label: w("reviewVisual"), children: <Flex vertical gap="middle">
          {report.document.items.map((item, index) => <Flex key={index} vertical gap="small">
            <Checkbox checked={selected.includes(index)} disabled={addDisabled || ["pass", "passed"].includes(item.status)}
              onChange={(event) => { setChosen(report); setSelection({ id: report.id,
                indices: event.target.checked ? [...selected, index] : selected.filter((i) => i !== index) }); }}>
              {w(reviewCategoryKeys[item.category])}</Checkbox>
            <Tag color={item.status === "issue" ? "warning" : ["pass", "passed"].includes(item.status) ? "success" : "default"}>{w(statusKeys[item.status])}</Tag>
            {item.location && <Typography.Text>{w("reviewLocation", { location: item.location })}</Typography.Text>}
            <Typography.Paragraph>{item.evidence}</Typography.Paragraph>
            {item.suggestion && <Typography.Paragraph>{w("reviewSuggestion", { suggestion: item.suggestion })}</Typography.Paragraph>}
          </Flex>)}
        </Flex> },
      ]} />
      {addDisabled && <Typography.Text type="secondary">{w("reviewChooseBase")}</Typography.Text>}
      <Button disabled={addDisabled || !selected.length} onClick={() => { onAdd(report, selected); setSelection(undefined); setNotice(w("reviewAdded")); }}>{w("reviewAdd")}</Button>
      {notice && <Alert type="success" title={notice} />}
    </>}
    {review.more && <Button onClick={review.loadMore} loading={review.historyLoading}>{w("moreHistory")}</Button>}
  </Flex>;
}
