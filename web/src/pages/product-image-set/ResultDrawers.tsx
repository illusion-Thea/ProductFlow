import { useState } from "react";
import { Alert, Button, Card, Drawer, Empty, Flex, Form, Image, Input, Modal, Select, Tabs, Tag, Tooltip, Typography } from "antd";
import { useI18n } from "../../lib/preferences";
import type { ResultItem } from "./model";

export interface EditDraft { prompt: string; copy: string }
export function EditDrawer({ item, draft, onChange, onSave, onClose }: {
  item: ResultItem; draft: EditDraft; onChange: (draft: EditDraft) => void; onSave: () => void; onClose: () => void;
}) {
  const { t } = useI18n();
  const version = item.versions.find((v) => v.id === item.selected)!;
  const imageChanged = draft.prompt !== version.prompt;
  const changed = imageChanged || draft.copy !== version.copy;
  return <Drawer open onClose={onClose} size={560} styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}
    title={t("sets.editTitle", { title: `${t(`sets.kind.${item.kind}`)} ${item.number}` })}
    footer={<Flex justify="space-between" gap="small"><Button onClick={onClose}>{t("sets.back")}</Button>
      <Button type="primary" disabled={!changed || !draft.prompt.trim()} onClick={onSave}>
        {t(imageChanged ? "sets.previewImageEdit" : "sets.previewCopyEdit")}</Button></Flex>}>
    <Flex vertical gap="middle">
      <Alert showIcon type="info" title={t("sets.demoTag")} description={t("sets.demoEditNotice")} />
      <Image src={version.image} alt={t("sets.demoImage")} height={240} width="100%" style={{ objectFit: "contain" }} />
      <Typography.Paragraph type="secondary">{t("sets.editHint")}</Typography.Paragraph>
      <Form layout="vertical">
        <Form.Item label={t("sets.copy")} htmlFor="edit-set-copy"><Input.TextArea id="edit-set-copy" value={draft.copy}
          autoSize={{ minRows: 3, maxRows: 8 }} onChange={(e) => onChange({ ...draft, copy: e.target.value })} /></Form.Item>
        <Form.Item label={t("sets.prompt")} htmlFor="edit-set-prompt"><Input.TextArea id="edit-set-prompt" value={draft.prompt}
          autoSize={{ minRows: 5, maxRows: 12 }} onChange={(e) => onChange({ ...draft, prompt: e.target.value })} /></Form.Item>
      </Form>
    </Flex>
  </Drawer>;
}

export function HistoryDrawer({ open, demo, items, onVersion, onClose }: {
  open: boolean; demo: boolean; items: ResultItem[]; onVersion: (id: string, version: number) => void; onClose: () => void;
}) {
  const { t } = useI18n();
  return <Drawer open={open} onClose={onClose} size={480} title={t("sets.historyTitle")}
    styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}>
    {!demo ? <Empty description={<><Typography.Paragraph>{t("sets.historyEmpty")}</Typography.Paragraph>
      <Typography.Text type="secondary">{t("sets.historyHint")}</Typography.Text></>} /> : <Flex vertical gap="middle">
      <Alert type="info" showIcon title={t("sets.demoTitle")} description={t("sets.demoNotice")} />
      {items.filter((item) => item.versions.length).map((item) => <Card key={item.id} size="small"
        title={`${t(`sets.kind.${item.kind}`)} ${item.number}`}>
        <Flex vertical gap="middle">{[...item.versions].reverse().map((version) => <Flex key={version.id} gap="middle" align="center">
          <Image src={version.image} alt={t("sets.demoImage")} width={64} />
          <Flex vertical gap="small" style={{ flex: 1, minWidth: 0 }}>
            <Flex wrap gap="small"><Typography.Text>{t("sets.version", { number: version.id })}</Typography.Text>
              <Tag>{t(`sets.feedback.${version.feedback}`)}</Tag></Flex>
            <Button size="small" onClick={() => onVersion(item.id, version.id)} disabled={version.id === item.selected}>
              {version.id === item.selected ? t("sets.currentVersion") : t("sets.viewVersion", { number: version.id })}</Button>
          </Flex>
        </Flex>)}</Flex>
      </Card>)}
    </Flex>}
  </Drawer>;
}

export function AssociationDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  return <Modal open onCancel={onClose} title={t("sets.associateTitle")} footer={
    <Flex justify="space-between"><Button onClick={onClose}>{t("sets.cancel")}</Button>
      <Tooltip title={t("sets.unavailable")}><span><Button type="primary" disabled>{t("sets.associate")}</Button></span></Tooltip></Flex>
  }>
    <Typography.Paragraph type="secondary">{t("sets.associateHint")}</Typography.Paragraph>
    <Alert type="info" showIcon title={t("sets.unavailable")} />
    <Tabs items={[
      { key: "existing", label: t("sets.existingProduct"), children: <Select disabled style={{ width: "100%" }}
        aria-label={t("sets.chooseProduct")} placeholder={t("sets.chooseProduct")} options={[]} /> },
      { key: "new", label: t("sets.newProduct"), children: <Form layout="vertical">
        <Form.Item label={t("sets.productName")} htmlFor="set-product-name"><Input id="set-product-name" value={name}
          onChange={(e) => setName(e.target.value)} /></Form.Item></Form> },
    ]} />
  </Modal>;
}
