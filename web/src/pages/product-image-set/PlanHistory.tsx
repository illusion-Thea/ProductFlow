import { useInfiniteQuery } from "@tanstack/react-query";
import { Alert, Button, Collapse, Drawer, Empty, Flex, Spin, Tag, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetDraft } from "../../lib/types";
import { PLAN_FIELDS, planKey } from "./planDraft";
import { PlanSources } from "./PlanSources";

export function PlanHistory({ id, language, currentId, disabled, dirty, pending, notice, error, onResolve, onSelect, onClose }: {
  id: string; language: ImageSetDraft["language"]; currentId?: string; disabled: boolean; dirty: boolean;
  pending: boolean; notice: string; error: string; onResolve: () => void;
  onSelect: (versionId: string) => void; onClose: () => void;
}) {
  const { t } = useI18n();
  const query = useInfiniteQuery({ queryKey: ["image-set-plan-history", id, language],
    queryFn: ({ pageParam }) => api.listImageSetPlans(id, language, pageParam), initialPageParam: 0,
    getNextPageParam: (last, pages) => last.length === 30 ? pages.reduce((total, page) => total + page.length, 0) : undefined,
    retry: false });
  const versions = query.data?.pages.flat() ?? [];
  return <Drawer open title={t("sets.planHistory")} size={680} onClose={onClose}>
    <Typography.Paragraph type="secondary">{t("sets.unknown")}</Typography.Paragraph>
    {error && <Alert type="error" title={error} showIcon role="alert" />}
    {notice && <Alert type="success" title={notice} showIcon />}
    {pending && <Alert type="warning" title={t("sets.pendingWrite")} showIcon
      description={<Button onClick={onResolve}>{t("sets.resolveWrite")}</Button>} />}
    {query.isPending && <Spin />}
    {query.error && <Alert type="error" title={t("sets.planLoadFailed")} />}
    {query.data && !versions.length && <Empty description={t("sets.emptyPlanHistory")} />}
    <Collapse items={versions.map((version) => ({ key: version.id,
      label: <span data-plan-version-label={version.id}>{new Date(version.created_at).toLocaleString("zh-CN")} · {t(version.id === currentId ? "sets.currentPlan" : "sets.oldPlan")}</span>,
      children: <Flex vertical gap="middle" data-plan-version={version.id}>
        <Button type="primary" disabled={disabled || version.id === currentId}
          onClick={() => onSelect(version.id)}>{t(version.id === currentId ? "sets.currentPlan" : dirty ? "sets.saveAndSelectPlan" : "sets.selectPlan")}</Button>
        <Tag>{t(version.source === "ai" ? "sets.aiPlanVersion" : "sets.manualPlanVersion")}</Tag>
        {version.document.items.map((entry) => <section key={planKey(entry)}>
          <Typography.Title level={5}>{t(`sets.kind.${entry.kind}`)} {entry.number}</Typography.Title>
          {PLAN_FIELDS.map((field) => <div key={field}>
            <Typography.Text strong>{t(`sets.${field}`)}</Typography.Text>
            {entry[field].origin === "manual" && <Tag>{t("sets.manualEdited")}</Tag>}
            <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{entry[field].text || t("sets.emptyPlanField")}</Typography.Paragraph>
            <PlanSources id={id} section={entry[field]} />
          </div>)}
        </section>)}
        {version.suggestions && <Collapse items={[{ key: "raw", label: t("sets.originalPlanSuggestions"),
          children: version.suggestions.items.map((entry) => <section key={planKey(entry)}>
            <Typography.Title level={5}>{t(`sets.kind.${entry.kind}`)} {entry.number}</Typography.Title>
            {PLAN_FIELDS.map((field) => <div key={field}>
              <Typography.Text strong>{t(`sets.${field}`)}</Typography.Text>
              <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{entry[field].text || t("sets.emptyPlanField")}</Typography.Paragraph>
              <PlanSources id={id} section={entry[field]} />
            </div>)}
          </section>),
        }]} />}
      </Flex>,
    }))} />
    {query.hasNextPage && <Button loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
      {t("sets.morePlans")}</Button>}
  </Drawer>;
}
