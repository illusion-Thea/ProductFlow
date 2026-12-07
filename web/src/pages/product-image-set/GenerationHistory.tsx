import { useInfiniteQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Drawer, Empty, Flex, Image, Spin, Tag, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetFeedback } from "../../lib/types";
import { ResultFeedbackActions } from "./ResultFeedbackActions";

interface Props { id: string; itemId: string; roundId?: string; onClose: () => void; onSelect: (composite: ImageSetComposite) => void;
  onSelectRound: (composite: ImageSetComposite) => void; onExport: (composite: ImageSetComposite) => void;
  disabled: boolean; onFeedback: (composite: ImageSetComposite, feedback: ImageSetFeedback) => void;
  onAudit: (composite: ImageSetComposite) => void }
export function GenerationHistory({ id, itemId, roundId, onClose, onSelect, onSelectRound, disabled, onFeedback, onAudit, onExport }: Props) {
  const { t } = useI18n();
  const query = useInfiniteQuery({ queryKey: ["image-set-composites", id, itemId], initialPageParam: 0, retry: false,
    queryFn: ({ pageParam }) => api.listImageSetComposites(id, itemId, pageParam),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined });
  const versions = query.data?.pages.flat() ?? [];
  return <Drawer open title={t("sets.generation.history")} size={620} onClose={onClose}
    styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}>
    {query.isLoading && <Spin />}
    {query.error && <Alert type="error" title={t("sets.generation.loadFailed")} action={<Button onClick={() => void query.refetch()}>{t("sets.generation.refresh")}</Button>} />}
    {!versions.length && !query.isLoading && <Empty description={t("sets.composition.emptyHistory")} />}
    <Flex vertical gap="middle">{versions.map((version) => <Card key={version.id} size="small"
      title={t("sets.generation.version", { version: version.version_no })} extra={<Tag>{t(`sets.language.${version.language}`)}</Tag>}>
      <Flex gap="middle" align="start">
        <Image src={api.toApiUrl(version.preview_url)} width={140} alt={t("sets.generation.preview")} preview={false} />
        <Flex vertical gap="small" style={{ minWidth: 0 }}>
          <Typography.Text>{new Date(version.created_at).toLocaleString("zh-CN")}</Typography.Text>
          <Tag>{version.width} × {version.height}</Tag>
          <Tag>{t(version.generation_id === roundId ? "sets.result.thisRound" : "sets.result.anotherRound")}</Tag>
          <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{version.copy || t("sets.generation.copyEmpty")}</Typography.Paragraph>
          {version.is_late && <Tag>{t("sets.generation.late")}</Tag>}
          <ResultFeedbackActions composite={version} disabled={disabled} onFeedback={onFeedback} onHistory={onAudit} />
          <Button onClick={() => onSelect(version)}>{t("sets.generation.preview")}</Button>
          {version.generation_id !== roundId && <Button onClick={() => onSelectRound(version)}>{t("sets.result.openRound")}</Button>}
          <Button onClick={() => onExport(version)}>{t("sets.export.open")}</Button>
        </Flex>
      </Flex>
    </Card>)}</Flex>
    {query.hasNextPage && <Button onClick={() => void query.fetchNextPage()} loading={query.isFetchingNextPage}>{t("sets.composition.more")}</Button>}
  </Drawer>;
}
