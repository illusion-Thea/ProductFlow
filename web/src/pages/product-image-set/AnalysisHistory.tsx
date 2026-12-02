import { useInfiniteQuery } from "@tanstack/react-query";
import { Alert, Button, Collapse, Drawer, Empty, Flex, Image, Spin, Tag, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import { INFO_FIELDS } from "./model";

export function AnalysisHistory({ id, currentId, onClose }: { id: string; currentId?: string | null; onClose: () => void }) {
  const { t } = useI18n();
  const query = useInfiniteQuery({ queryKey: ["image-set-analyses", id],
    queryFn: ({ pageParam }) => api.listImageSetAnalyses(id, pageParam), initialPageParam: 0,
    getNextPageParam: (last, pages) => last.length === 30 ? pages.reduce((total, page) => total + page.length, 0) : undefined,
    retry: false });
  const analyses = query.data?.pages.flat() ?? [];
  return <Drawer open title={t("sets.analysisHistory")} size={680} onClose={onClose}>
    <Typography.Paragraph type="secondary">{t("sets.unknown")}</Typography.Paragraph>
    {query.isPending && <Spin />}
    {query.error && <Alert type="error" title={t("sets.loadFailed")} />}
    {query.data && analyses.length === 0 && <Empty description={t("sets.emptyAnalysis")} />}
    <Collapse items={analyses.map((analysis) => ({ key: analysis.id,
      label: `${new Date(analysis.created_at).toLocaleString("zh-CN")} · ${t(analysis.id === currentId ? "sets.latestAnalysis" : "sets.historyAnalysis")}`,
      children: INFO_FIELDS.map((field) => <section key={field}>
        <Typography.Title level={5}>{t(`sets.info.${field}`)}</Typography.Title>
        <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{analysis.result[field].text}</Typography.Paragraph>
        {analysis.result[field].sources.map((source, index) => <Flex vertical key={index} gap={4}>
          <div><Tag>{t(`sets.source.${source.kind}`)}</Tag><Typography.Text>{source.explanation}</Typography.Text></div>
          {source.asset_ids.length > 0 && <Flex gap="small" wrap>
            {source.asset_ids.map((assetId, index) => <Image key={assetId} width={72}
              src={api.toApiUrl(`/api/image-sets/${id}/assets/${assetId}/preview`)}
              alt={t("sets.evidenceImage", { index: index + 1 })} />)}
          </Flex>}
        </Flex>)}
        {analysis.result[field].unknowns.length > 0 && <Typography.Paragraph type="warning">
          {t("sets.unknownItems", { items: analysis.result[field].unknowns.join("；") })}</Typography.Paragraph>}
      </section>),
    }))} />
    {query.hasNextPage && <Button loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
      {t("sets.moreAnalysis")}</Button>}
  </Drawer>;
}
