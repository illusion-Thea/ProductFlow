import { useState } from "react";
import { Alert, Button, Card, Empty, Flex, Input, Modal, Tag, Typography, theme } from "antd";
import { Image as ImageIcon, Search } from "lucide-react";
import { uploadT } from "./messages";
import type { UploadImageSource } from "./types";

const EXAMPLES = {
  gallery: ["galleryWhite", "galleryScene", "galleryDetail"],
  products: ["productBasic", "productDetail", "productAngles"],
} as const;

function SourceExamples({ source }: { source: UploadImageSource }) {
  const { token } = theme.useToken();
  const [search, setSearch] = useState("");
  const names = EXAMPLES[source].map((key) => ({ key, name: uploadT(key) }));
  const filtered = names.filter(({ name }) => name.includes(search.trim()));
  return <Flex vertical gap="middle">
    <Alert type="info" showIcon title={uploadT("sourcePreview")}
      description={uploadT("sourceNotice", { source: uploadT(source) })} />
    <Input allowClear value={search} onChange={(event) => setSearch(event.target.value)}
      prefix={<Search size={16} aria-hidden />} placeholder={uploadT("sourceSearchPlaceholder")}
      aria-label={uploadT("sourceSearch", { source: uploadT(source) })} />
    <Typography.Text type="secondary" role="status">{uploadT("examplesCount", { count: filtered.length })}</Typography.Text>
    {filtered.length ? <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: token.marginSM }}>
      {filtered.map(({ key, name }) => <Card key={key} size="small" title={name} extra={<Tag>{uploadT("example")}</Tag>}>
        <Flex vertical align="center" justify="center" gap="small"
          style={{ height: 120, background: token.colorFillQuaternary, color: token.colorTextSecondary }}>
          <ImageIcon size={32} aria-hidden />
          <Typography.Text type="secondary">{uploadT("examplePreview")}</Typography.Text>
        </Flex>
      </Card>)}
    </div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={uploadT("noExamples")} />}
  </Flex>;
}

export function UploadSourceDialog({ source, onClose }: { source: UploadImageSource | null; onClose: () => void }) {
  return <Modal open={source !== null} title={source ? uploadT(source) : undefined} onCancel={onClose}
    width={720} destroyOnHidden footer={<Flex justify="end" gap="small" wrap>
      <Button onClick={onClose}>{uploadT("close")}</Button>
      <Button type="primary" disabled>{uploadT("importUnavailable")}</Button>
    </Flex>}>
    {source && <SourceExamples key={source} source={source} />}
  </Modal>;
}
