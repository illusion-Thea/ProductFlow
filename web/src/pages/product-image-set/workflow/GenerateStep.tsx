import { Alert, Button, Checkbox, Flex, Typography } from "antd";
import { api } from "../../../lib/api";
import type { ImageSetGeneration, ImageSetGenerationAction, ImageSetImageOperation } from "../../../lib/types";
import type { ImageSetWorkflowContext } from "../../../lib/imageSetWorkflowTypes";
import { operationLabel } from "../generationState";
import { useI18n } from "../../../lib/preferences";
import { workflowT as w } from "./messages";

export function GenerateStep({ context, selected, onSelect, disabled, actionDisabled, operation, round, action }: {
  context: ImageSetWorkflowContext; selected: string[]; onSelect: (values: string[]) => void; disabled: boolean;
  actionDisabled: boolean; operation?: ImageSetImageOperation | null; round?: ImageSetGeneration;
  action: (action: ImageSetGenerationAction) => void;
}) {
  const { t } = useI18n();
  const labels = { cancel: "cancel", retry: "retry", "close-wait": "closeWait", "resume-local": "resumeLocal", "end-local": "endLocal" } as const;
  const actions: ImageSetGenerationAction[] = [];
  const retryOriginal = operation?.state === "cancelled" && operation.kind === "image" && operation.cost_state === null
    && round?.workflow_mode === "reference_guided" && round.kind === "whole"
    && round.items.some((item) => item.operation?.id === operation.id && !item.composite);
  if (operation && !round?.cancel_requested) {
    if (["queued", "running", "dispatch_blocked"].includes(operation.state)) actions.push("cancel");
    if (operation.state === "unknown") actions.push(operation.wait_closed ? "retry" : "close-wait");
    if (operation.state === "failed" || retryOriginal) actions.push("retry");
    if (operation.state === "awaiting_local_decision") actions.push("resume-local", "end-local", "cancel");
  }
  return <div className="set-workflow-step"><Typography.Paragraph>{w(operation ? "frozenInputs" : "generationInputs")}</Typography.Paragraph>
    {!operation && <Flex vertical gap="small">{context.snapshot.product_assets.map((asset, index) => <Checkbox key={asset.asset_id}
      disabled={disabled || Boolean(operation) || index === 0} checked={selected.includes(asset.asset_id)}
      onChange={(e) => onSelect(e.target.checked ? [...selected, asset.asset_id] : selected.filter((id) => id !== asset.asset_id))}>
      <img src={api.imageSetAssetPreviewUrl(context.set_id, asset.asset_id)} alt="" style={{ width: 40, height: 40, objectFit: "contain", marginRight: 8 }} />
      {w(index === 0 ? "primaryOriginal" : "extraOriginal", { number: index + 1 })}
    </Checkbox>)}</Flex>}
    {operation && <Alert type={operation.error ? "warning" : "info"} title={t(operationLabel(operation))}
      description={<>{operation.error && <p>{operation.error}</p>}{operation.is_mock && <p>{w("mock")}</p>}
        {operation.request_id && <Typography.Paragraph copyable>{operation.request_id}</Typography.Paragraph>}
        {operation.cost_state === "unconfirmed" && <p>{w("cost")}</p>}
        <Flex gap="small" wrap>{actions.map((name) => <Button key={name} size="small"
          disabled={actionDisabled || name === "retry" && disabled} onClick={() => action(name)}>{w(retryOriginal ? "retryOriginal" : labels[name])}</Button>)}</Flex>
      </>} />}
    <Typography.Paragraph type="secondary">{w("busyOther")}</Typography.Paragraph>
  </div>;
}
