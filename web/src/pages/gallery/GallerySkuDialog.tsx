import { Alert, AutoComplete, Button, Flex, Input, Modal, Tag, Typography, theme } from "antd";
import { Folder, Info, Tag as TagIcon } from "lucide-react";
import { useState } from "react";

import { GalleryImage } from "../../components/GalleryImage";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { GalleryEntry, GallerySkuOption } from "../../lib/types";

export function GallerySkuDialog({ entries, options, optionsFailed, saving, error, needsRefresh, refreshing, onRefresh, onSave, onCancel }: {
  entries: GalleryEntry[]; options: GallerySkuOption[]; optionsFailed: boolean; saving: boolean; error: string | null;
  needsRefresh: boolean; refreshing: boolean; onRefresh: () => void; onSave: (sku: string) => void; onCancel: () => void;
}) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const [draft, setDraft] = useState("");
  const [validation, setValidation] = useState("");
  const [optionsOpen, setOptionsOpen] = useState(false);
  const normalized = draft.trim();
  const target = options.find(option => option.sku === normalized);
  const moving = entries.filter(entry => entry.sku !== null && entry.sku !== normalized).length;
  const submit = () => {
    if (saving || refreshing || needsRefresh) return;
    if (!normalized) { setValidation(t("gallery.skuRequired")); return; }
    if ([...normalized].length > 160) { setValidation(t("gallery.skuTooLong")); return; }
    onSave(normalized);
  };
  return <Modal open centered width={526} title={t("gallery.bind")} onCancel={onCancel}
    maskClosable={!saving && !refreshing} closable={!saving && !refreshing} keyboard={!saving && !refreshing}
    footer={<Flex align="center" justify="space-between" gap="small">
      <Typography.Text type="secondary">{t("gallery.imageCount", { count: entries.length })}</Typography.Text>
      <Flex gap="small"><Button onClick={onCancel} disabled={saving || refreshing}>{t("common.cancel")}</Button>
        <Button type="primary" onClick={submit} loading={saving} disabled={needsRefresh || refreshing}>{t("gallery.confirmBind")}</Button></Flex>
    </Flex>}>
    <Typography.Paragraph type="secondary">{t("gallery.bindHint")}</Typography.Paragraph>
    <Flex gap="small" style={{ marginBottom: token.marginLG }}>
      {entries.slice(0, 5).map(entry => <div key={entry.id} style={{ width: 52, height: 52, overflow: "hidden", borderRadius: token.borderRadiusSM, background: token.colorFillAlter }}>
        <GalleryImage src={api.toApiUrl(entry.image.thumbnail_url)} alt={entry.image.original_filename} />
      </div>)}{entries.length > 5 && <Typography.Text type="secondary">+{entries.length - 5}</Typography.Text>}
    </Flex>
    {error && <Alert type="error" showIcon title={error} style={{ marginBottom: token.marginSM }}
      action={needsRefresh ? <Button onClick={onRefresh} loading={refreshing}>{t("gallery.refreshSelection")}</Button> : undefined} />}
    {optionsFailed && <Alert type="warning" showIcon title={t("gallery.optionsFailed")} style={{ marginBottom: token.marginSM }} />}
    <label htmlFor="gallery-bind-sku" style={{ display: "block", marginBottom: token.marginXS }}>{t("gallery.sku")}</label>
    <AutoComplete style={{ width: "100%" }} value={draft} disabled={saving || refreshing}
      onOpenChange={setOptionsOpen}
      onChange={value => { setDraft(value); setValidation(""); }} options={options.map(option => ({ value: option.sku,
        label: <Flex justify="space-between" gap="small"><span>{option.sku}</span><Typography.Text type="secondary">{t("gallery.imageCount", { count: option.count })}</Typography.Text></Flex> }))}
      filterOption={(input, option) => String(option?.value ?? "").toLowerCase().includes(input.trim().toLowerCase())}>
      <Input id="gallery-bind-sku" autoFocus aria-required aria-invalid={Boolean(validation)} aria-describedby="gallery-sku-help"
        placeholder={t("gallery.skuPlaceholder")} prefix={<TagIcon size={15} />} status={validation ? "error" : undefined}
        onPressEnter={event => { if (!event.nativeEvent.isComposing && !optionsOpen) submit(); }} />
    </AutoComplete>
    <Typography.Paragraph id="gallery-sku-help" type={validation ? "danger" : "secondary"} role={validation ? "alert" : undefined}
      style={{ marginTop: token.marginXS, fontSize: token.fontSizeSM }}>{validation || t("gallery.skuHelp")}</Typography.Paragraph>
    {normalized && <Flex align="center" gap="small" style={{ padding: token.paddingSM, borderRadius: token.borderRadius, background: token.colorFillAlter }}>
      <Folder size={17} /><div style={{ flex: 1, minWidth: 0 }}><Typography.Text strong style={{ overflowWrap: "anywhere" }}>{normalized}</Typography.Text>
        <div><Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{target
          ? t("gallery.skuMerged", { count: target.count + entries.filter(entry => entry.sku !== normalized).length })
          : t("gallery.skuNew")}</Typography.Text></div></div>{target && <Tag>{t("gallery.skuExisting")}</Tag>}
    </Flex>}
    {moving > 0 && normalized && <Flex align="start" gap="small" style={{ marginTop: token.marginSM, color: token.colorTextSecondary }}>
      <Info size={15} style={{ flexShrink: 0, marginTop: 3 }} /><Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{t("gallery.skuMoving", { count: moving })}</Typography.Text>
    </Flex>}
  </Modal>;
}
