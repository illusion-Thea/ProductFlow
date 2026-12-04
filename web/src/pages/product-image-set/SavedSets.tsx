import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Drawer, Empty, Flex, Pagination, Spin, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";

export function SavedSets({ onSelect, onClose }: { onSelect: (id: string) => void; onClose: () => void }) {
  const { t } = useI18n();
  const [page, setPage] = useState(1);
  const query = useQuery({ queryKey: ["image-sets", page], queryFn: () => api.listImageSets((page - 1) * 30), retry: false });
  return <Drawer open title={t("sets.savedSets")} size={560} onClose={onClose}>
    <Button onClick={() => void query.refetch()}>{t("sets.refresh")}</Button>
    {query.isPending && <Spin />}
    {query.error && <Alert type="error" title={t("sets.loadFailed")} />}
    {query.data?.total === 0 && <Empty description={t("sets.emptySaved")} />}
    <Flex vertical gap="middle" style={{ marginBlock: 16 }}>
      {query.data?.items.map((item) => <Flex key={item.id} justify="space-between" gap="middle" align="center">
        <div style={{ minWidth: 0 }}><Typography.Paragraph ellipsis={{ rows: 2 }} style={{ marginBottom: 4 }}>
          {item.title || item.product_name || t("sets.unnamed")}</Typography.Paragraph>
          <Typography.Text type="secondary">{new Date(item.updated_at).toLocaleString("zh-CN")}</Typography.Text></div>
        <Button onClick={() => onSelect(item.id)}>{t("sets.openSaved")}</Button>
      </Flex>)}
    </Flex>
    <Pagination current={page} total={query.data?.total ?? 0} pageSize={30} showSizeChanger={false} onChange={setPage} />
  </Drawer>;
}
