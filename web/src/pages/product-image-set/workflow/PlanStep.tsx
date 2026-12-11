import { Input, Typography } from "antd";
import type { ReactNode } from "react";
import { workflowT as w } from "./messages";

export function PlanStep({ copy, prompt, disabled, onCopy, onPrompt, history }: {
  copy: string; prompt: string; disabled: boolean; onCopy: (value: string) => void; onPrompt: (value: string) => void;
  history?: ReactNode;
}) {
  return <div className="set-workflow-step">
    {history}
    <label htmlFor="workflow-copy"><Typography.Text strong>{w("copy")}</Typography.Text></label>
    <Input.TextArea id="workflow-copy" value={copy} rows={3} disabled={disabled} onChange={(e) => onCopy(e.target.value)} placeholder={w("copyHint")} />
    <Typography.Text type="secondary">{w("copyHint")}</Typography.Text>
    <label htmlFor="workflow-prompt"><Typography.Text strong>{w("prompt")}</Typography.Text></label>
    <Input.TextArea id="workflow-prompt" value={prompt} rows={7} disabled={disabled} onChange={(e) => onPrompt(e.target.value)} placeholder={w("promptHint")} />
    <Typography.Text type="secondary">{w("saveHint")}</Typography.Text>
  </div>;
}
