import { Alert, Button, Dropdown, Flex, Modal, Spin, Tag, Typography, type MenuProps } from "antd";
import { Download, Ellipsis, History, Pencil } from "lucide-react";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetFeedback, ImageSetGenerationAction, ImageSetGenerationItem, ImageSetImageOperation } from "../../lib/types";
import { operationInFlight, operationLabel } from "./generationState";
import { ImageStage } from "./ImageWorkbench";
import { ExportPreviewBar } from "./ResultInspector";
import type { useImageSetExports } from "./useImageSetExports";

interface Props {
  item: ImageSetGenerationItem; composite?: ImageSetComposite | null; loading: boolean; loadError: boolean;
  disabled: boolean; cancelled: boolean;
  onSelect: (compositeId?: string) => void; onHistory: () => void; onEdit: (composite: ImageSetComposite) => void;
  onAction: (operation: ImageSetImageOperation, action: ImageSetGenerationAction) => void;
  onRevise: (composite: ImageSetComposite) => void; onFeedback: (composite: ImageSetComposite, feedback: ImageSetFeedback) => void;
  onCurrent: (compositeId: string | null) => void; onAudit: (composite: ImageSetComposite) => void;
  exports: ReturnType<typeof useImageSetExports>; onExport: () => void;
}
export function GenerationCard({ item, composite, loading, loadError, disabled, cancelled, onSelect, onHistory, onEdit, onAction,
  onRevise, onFeedback, onCurrent, onAudit, exports, onExport }: Props) {
  const { t } = useI18n();
  const [modal, context] = Modal.useModal();
  const operation = item.operation;
  const oldVersion = Boolean(composite && composite.id !== item.composite?.id);
  const active = operationInFlight(operation);
  if (!operation) return null;
  const current = composite?.id === item.current_composite?.id;
  const menu: MenuProps["items"] = composite ? [
    { key: "revise", label: t(cancelled ? "sets.revision.newRound" : composite?.render_mode === "native" ? "sets.native.revise" : "sets.revision.title"), disabled: disabled || active,
      onClick: () => { onSelect(composite.id); onRevise(composite); } },
    { type: "divider" },
    ...(["adopted", "discarded", "undecided"] as const).filter((value) => value !== composite.feedback).map((value) => ({
      key: value, label: t(value === "adopted" ? "sets.result.adopt" : value === "discarded" ? "sets.result.discard" : "sets.result.reset"),
      disabled, onClick: () => onFeedback(composite, value),
    })),
    { key: "current", label: t(current ? "sets.result.clearCurrent" : "sets.result.setCurrent"),
      disabled: disabled || composite.generation_item_id !== item.id || !current && composite.feedback !== "adopted",
      onClick: () => onCurrent(current ? null : composite.id) },
    { key: "audit", label: t("sets.result.audit"), onClick: () => onAudit(composite) },
    { type: "divider" },
    ...(oldVersion && item.composite ? [{ key: "latest", label: t("sets.generation.viewLatest"), onClick: () => onSelect(item.composite!.id) }] : []),
    ...(item.current_composite && !current ? [{ key: "viewCurrent", label: t("sets.result.viewCurrent"), onClick: () => onSelect(item.current_composite!.id) }] : []),
  ] : [];
  menu.push({ key: "details", label: t("sets.workspace.requestDetails"), onClick: () => modal.info({
    title: t("sets.workspace.requestDetails"), content: <Flex vertical gap="small">
      <Typography.Text>{t(operationLabel(operation))}</Typography.Text>
      <Typography.Text style={{ overflowWrap: "anywhere" }}>{t("sets.generation.request")}：{operation.request_id ?? "—"}</Typography.Text>
      {!operation.is_mock && operation.cost_state === "unconfirmed" && <Typography.Text>{t("sets.generation.costUnknown")}</Typography.Text>}
    </Flex>, okText: t("sets.done"),
  }) });
  return <ImageStage title={`${t(`sets.kind.${item.kind}`)} ${item.number}`} width={exports.previewFile?.width ?? composite?.width ?? item.width}
    height={exports.previewFile?.height ?? composite?.height ?? item.height}
    src={composite ? api.toApiUrl(exports.previewFile?.preview_url ?? composite.preview_url) : undefined}
    toolbar={composite && <ExportPreviewBar exports={exports} />}
    onPreview={() => { if (composite) onSelect(composite.id); }}
    status={<><Tag color={operation.state === "succeeded" ? "success" : operation.state === "failed" ? "error" : "processing"}>
      {t(operationLabel(operation))}</Tag>{operation.is_mock && <Tag color="warning">{t("sets.workspace.mock")}</Tag>}</>}
    hint={loading ? <Spin /> : loadError ? t("sets.generation.loadFailed") : composite ? undefined : t(operationLabel(operation))}
    footer={<>{context}
      {operation.error && <Alert type="warning" showIcon title={operation.error} />}
      {loadError && <Alert type="error" title={t("sets.generation.loadFailed")} />}
      {composite && <Flex className="set-result-action-row" justify="space-between" align="center" gap="small" wrap>
        <Flex gap={6} wrap align="center">
          <Button type="text" icon={<History size={15} aria-hidden />} onClick={onHistory}>
            {t("sets.generation.version", { version: composite.version_no })}</Button>
          <Tag color={composite.feedback === "adopted" ? "success" : undefined}>{t(`sets.result.${composite.feedback}`)}</Tag>
          {current && <Tag color="blue">{t("sets.result.current")}</Tag>}
          {composite.is_late && <Tag>{t("sets.generation.late")}</Tag>}
          {oldVersion && <Typography.Text type="secondary">{t("sets.workspace.historyVersion")}</Typography.Text>}
        </Flex>
        <Flex gap="small">
          {composite.render_mode === "native"
            ? <Button icon={<Pencil size={15} aria-hidden />} disabled={disabled || active}
                onClick={() => { onSelect(composite.id); onRevise(composite); }}>{t("sets.native.revise")}</Button>
            : <Button icon={<Pencil size={15} aria-hidden />} disabled={disabled || cancelled || active || composite.generation_id !== item.composite?.generation_id}
                onClick={() => { onSelect(composite.id); onEdit(composite); }}>{t("sets.workspace.editText")}</Button>}
          <Button type="primary" icon={<Download size={15} aria-hidden />} onClick={onExport}>{t("sets.export.open")}</Button>
          <Dropdown menu={{ items: menu }} trigger={["click"]} placement="topRight">
            <Button aria-label={t("sets.workspace.moreResult")} icon={<Ellipsis size={18} aria-hidden />} />
          </Dropdown>
        </Flex>
      </Flex>}
      {composite?.generation_item_id !== item.id && composite && <Typography.Text type="secondary">{t("sets.result.otherRound")}</Typography.Text>}
      <Flex gap="small" wrap>
        {!composite && <><Button onClick={onHistory}>{t("sets.generation.history")}</Button>
          <Dropdown menu={{ items: menu }} trigger={["click"]}><Button aria-label={t("sets.workspace.moreResult")} icon={<Ellipsis size={18} aria-hidden />} /></Dropdown></>}
        {!cancelled && active && <Button disabled={disabled} onClick={() => onAction(operation, "cancel")}>{t("sets.generation.cancelItem")}</Button>}
        {!cancelled && operation.state === "awaiting_local_decision" && <>
          <Button disabled={disabled} onClick={() => onAction(operation, "resume-local")}>{t("sets.resumeLocal")}</Button>
          <Button disabled={disabled} onClick={() => onAction(operation, "end-local")}>{t("sets.endLocal")}</Button>
        </>}
        {!cancelled && operation.state === "unknown" && !operation.wait_closed && <Button disabled={disabled}
          onClick={() => onAction(operation, "close-wait")}>{t("sets.generation.closeWait")}</Button>}
        {!cancelled && (operation.state === "failed" || operation.state === "unknown" && operation.wait_closed) && <Button disabled={disabled}
          onClick={() => onAction(operation, "retry")}>{t(operation.kind === "local_composition" ? "sets.resumeLocal" : "sets.generation.retry")}</Button>}
      </Flex>
    </>} />;
}
