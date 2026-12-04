import { useInfiniteQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Drawer, Empty, Flex, Spin, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite } from "../../lib/types";

interface Props { id: string; composite: ImageSetComposite; onClose: () => void }
export function ResultAuditDrawer({ id, composite, onClose }: Props) {
  const { t } = useI18n();
  const feedback = useInfiniteQuery({ queryKey: ["image-set-feedback-history", id, composite.id], initialPageParam: 0, retry: false,
    queryFn: ({ pageParam }) => api.imageSetFeedbackHistory(id, composite.id, pageParam),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined });
  const selection = useInfiniteQuery({ queryKey: ["image-set-selection-history", id, composite.generation_item_id], initialPageParam: 0, retry: false,
    queryFn: ({ pageParam }) => api.imageSetSelectionHistory(id, composite.generation_id, composite.generation_item_id, pageParam),
    getNextPageParam: (page, pages) => page.length === 20 ? pages.length * 20 : undefined });
  const actor = (label: string) => label === "shared_admin:image_sets" ? t("sets.result.sharedActor") : label;
  const feedbackRows = feedback.data?.pages.flat() ?? [];
  const selectionRows = selection.data?.pages.flat() ?? [];
  return <Drawer open title={t("sets.result.audit")} size={580} onClose={onClose} styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}>
    <Flex vertical gap="middle">
      <Typography.Text strong>{t("sets.generation.version", { version: composite.version_no })}</Typography.Text>
      {(feedback.error || selection.error) && <Alert type="error" title={t("sets.generation.loadFailed")}
        action={<Button onClick={() => { void feedback.refetch(); void selection.refetch(); }}>{t("sets.generation.refresh")}</Button>} />}
      <Card size="small" title={t("sets.result.feedbackHistory")}>
        {feedback.isLoading && <Spin />}
        {!feedback.isLoading && !feedback.error && !feedbackRows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("sets.result.auditEmpty")} />}
        {feedbackRows.map((event) => <Typography.Paragraph key={event.id}>
          {t(`sets.result.${event.previous_feedback}`)} → {t(`sets.result.${event.feedback}`)}<br />
          <Typography.Text type="secondary">{actor(event.actor_label)} · {new Date(event.created_at).toLocaleString("zh-CN")}</Typography.Text>
          {event.reason && <><br />{event.reason}</>}
        </Typography.Paragraph>)}
        {feedback.hasNextPage && <Button loading={feedback.isFetchingNextPage} onClick={() => void feedback.fetchNextPage()}>{t("sets.composition.more")}</Button>}
      </Card>
      <Card size="small" title={t("sets.result.selectionHistory")}>
        {selection.isLoading && <Spin />}
        {!selection.isLoading && !selection.error && !selectionRows.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("sets.result.auditEmpty")} />}
        {selectionRows.map((event) => <Typography.Paragraph key={event.id}>
          {event.composite_id ? t("sets.result.selectVersion", { version: event.version_no ?? "?" }) : t("sets.result.cleared")}<br />
          <Typography.Text type="secondary">{actor(event.actor_label)} · {new Date(event.created_at).toLocaleString("zh-CN")}</Typography.Text>
          {event.reason && <><br />{event.reason}</>}
        </Typography.Paragraph>)}
        {selection.hasNextPage && <Button loading={selection.isFetchingNextPage} onClick={() => void selection.fetchNextPage()}>{t("sets.composition.more")}</Button>}
      </Card>
    </Flex>
  </Drawer>;
}
