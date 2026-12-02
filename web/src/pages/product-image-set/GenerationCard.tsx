import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Empty, Flex, Image, Spin, Tag, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetGenerationAction, ImageSetGenerationItem, ImageSetImageOperation } from "../../lib/types";
import { operationInFlight, operationLabel } from "./generationState";

interface Props {
  rootId: string; item: ImageSetGenerationItem; selected?: string; disabled: boolean; cancelled: boolean;
  onSelect: (compositeId?: string) => void; onHistory: () => void; onEdit: (composite: ImageSetComposite) => void;
  onAction: (operation: ImageSetImageOperation, action: ImageSetGenerationAction) => void;
}
export function GenerationCard({ rootId, item, selected, disabled, cancelled, onSelect, onHistory, onEdit, onAction }: Props) {
  const { t } = useI18n();
  const version = useQuery({ queryKey: ["image-set-composite", rootId, selected], enabled: Boolean(selected && selected !== item.composite?.id),
    queryFn: () => api.getImageSetComposite(rootId, selected!), retry: false });
  const composite = selected && selected !== item.composite?.id ? version.data : item.composite;
  const operation = item.operation;
  const oldVersion = Boolean(selected && selected !== item.composite?.id);
  const active = operationInFlight(operation);
  return <Card className="set-result-card set-generated-card" size="small"
    title={`${t(`sets.kind.${item.kind}`)} ${item.number}`} extra={<Tag>{item.width} × {item.height}</Tag>}>
    <Flex vertical gap="small">
      <Tag color={operation.state === "succeeded" ? "success" : operation.state === "failed" ? "error" : "processing"}>
        {t(operationLabel(operation))}</Tag>
      {operation.is_mock && <Tag color="warning">{t("sets.generation.mock")}</Tag>}
      {version.isLoading && <Spin />}
      {version.error && <Alert type="error" title={t("sets.generation.loadFailed")} />}
      {composite ? <>
        <Image src={api.toApiUrl(composite.preview_url)} alt={`${t("sets.generation.preview")} ${t(`sets.kind.${item.kind}`)} ${item.number}`}
          style={{ width: "100%", aspectRatio: `${composite.width}/${composite.height}`, objectFit: "contain" }}
          preview={{ cover: t("sets.generation.preview"), onOpenChange: (open) => { if (open) onSelect(composite.id); } }} />
        <Flex gap="small" wrap><Tag>{t("sets.generation.version", { version: composite.version_no })}</Tag>
          <Tag>{t(`sets.language.${composite.language}`)}</Tag>{composite.is_late && <Tag>{t("sets.generation.late")}</Tag>}</Flex>
        <Typography.Paragraph ellipsis={{ rows: 3, expandable: true, symbol: t("sets.expand") }} style={{ whiteSpace: "pre-wrap", margin: 0 }}>
          {composite.copy || t("sets.generation.copyEmpty")}</Typography.Paragraph>
        {oldVersion && <Typography.Text type="secondary">{t("sets.generation.oldVersion")}</Typography.Text>}
        <Flex gap="small" wrap>
          <Button href={api.toApiUrl(composite.download_url)} download>{t("sets.generation.download")}</Button>
          <Button disabled={disabled || cancelled || active || composite.generation_id !== item.composite?.generation_id}
            onClick={() => { onSelect(composite.id); onEdit(composite); }}>{t("sets.generation.edit")}</Button>
        </Flex>
      </> : !version.isLoading && !version.error && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t(operationLabel(operation))} />}
      {operation.error && <Alert type="warning" showIcon title={operation.error} />}
      {!operation.is_mock && operation.cost_state === "unconfirmed" && <Typography.Text type="secondary">{t("sets.generation.costUnknown")}</Typography.Text>}
      {operation.request_id && <Typography.Text type="secondary" style={{ overflowWrap: "anywhere" }}>{t("sets.generation.request")}：{operation.request_id}</Typography.Text>}
      <Flex gap="small" wrap>
        <Button onClick={onHistory}>{t("sets.generation.history")}</Button>
        {oldVersion && item.composite && <Button onClick={() => onSelect()}>{t("sets.generation.viewLatest")}</Button>}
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
    </Flex>
  </Card>;
}
