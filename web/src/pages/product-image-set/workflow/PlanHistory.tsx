import { Alert, Button, Collapse, Flex, Typography } from "antd";
import type { WorkflowPromptVersion } from "../../../lib/imageSetWorkflowTypes";
import { workflowT as w } from "./messages";

export function PlanSummary({ document }: { document: WorkflowPromptVersion["document"] }) {
  return <>{(["reference_observations", "product_anchors", "change_items", "preserve_items", "conflicts", "unknowns"] as const).map((key, index) =>
    document[key]?.length ? <div key={key}><Typography.Text strong>{w((["observations", "anchors", "changes", "preserves", "conflicts", "unknowns"] as const)[index])}</Typography.Text>
      <ul>{document[key]!.map((text, i) => <li key={i}>{text}</li>)}</ul></div> : null)}</>;
}

export function PlanHistory({ rows, selectedId, disabled, onSelect, loading, error, more, loadMore, refresh }: {
  rows: WorkflowPromptVersion[]; selectedId?: string | null; disabled: boolean; onSelect: (id: string) => void;
  loading: boolean; error: unknown; more: boolean; loadMore: () => void; refresh: () => void;
}) {
  const candidate = rows.find((v) => v.applicable);
  const current = rows.find((v) => v.id === selectedId);
  const details = (row: WorkflowPromptVersion) => <Flex vertical gap="small">
    <PlanSummary document={row.document} />
    <Typography.Text strong>{w("copy")}</Typography.Text><Typography.Paragraph className="set-workflow-readonly">{row.copy || w("noCopy")}</Typography.Paragraph>
    <Typography.Text strong>{w("prompt")}</Typography.Text><Typography.Paragraph className="set-workflow-readonly">{row.visual_prompt}</Typography.Paragraph>
    {row.applicable ? <Button disabled={disabled} onClick={() => onSelect(row.id)}>{w("useCandidate")}</Button>
      : row.source !== "manual" && <Typography.Text type="secondary">{w("historical")}</Typography.Text>}
  </Flex>;
  return <>
    {Boolean(error) && <Alert type="error" title={w("historyError")} action={<Button onClick={refresh}>{w("refresh")}</Button>} />}
    {candidate && <Collapse items={[{ key: candidate.id, label: w("candidate"), children: details(candidate) }]} defaultActiveKey={[candidate.id]} />}
    {current && <Collapse items={[{ key: current.id, label: w("currentPlan"), children: <PlanSummary document={current.document} /> }]} />}
    <Collapse items={[{ key: "history", label: `${w("history")} · ${rows.length}`, children: <Flex vertical gap="small">
      {!rows.length && <Typography.Text type="secondary">{w("noHistory")}</Typography.Text>}
      <Collapse items={rows.map((row) => ({ key: row.id,
        label: `${new Date(row.created_at).toLocaleString("zh-CN")} · ${w(row.source === "manual" ? "manual" : row.source === "reference_analysis" ? "analysisSource" : "rewriteSource")}`,
        children: details(row) }))} />
      {more && <Button loading={loading} onClick={loadMore}>{w("moreHistory")}</Button>}
    </Flex> }]} />
  </>;
}
