import { Button, Card, Checkbox, Collapse, Flex, Form, Image, Input, Select, Space, Switch, Tooltip, Typography, theme } from "antd";
import { Expand, Minus, Plus, SlidersHorizontal, Trash2, Upload, WandSparkles } from "lucide-react";
import { ImageDropZone } from "../../components/ImageDropZone";
import { useI18n } from "../../lib/preferences";
import { INFO_FIELDS, KINDS, LANGUAGES, groupOf, totalCount, type Draft, type Group, type Info, type LocalImage } from "./model";

interface Props {
  draft: Draft; images: LocalImage[];
  onDraft: (draft: Draft) => void; onFiles: (files: File[], replace?: string) => void;
  onRemove: (id: string) => void; onSize: (group: Group) => void; onExpand: () => void;
}
export function InformationFields({ value, onChange, idPrefix = "set-info" }: { value: Info; onChange: (info: Info) => void; idPrefix?: string }) {
  const { t } = useI18n();
  return <Form layout="vertical">
    {INFO_FIELDS.map((field) => <Form.Item key={field} label={t(`sets.info.${field}`)} htmlFor={`${idPrefix}-${field}`}>
      <Input.TextArea id={`${idPrefix}-${field}`} value={value[field]} autoSize={{ minRows: 2, maxRows: 6 }}
        placeholder={t("sets.infoPlaceholder")} onChange={(e) => onChange({ ...value, [field]: e.target.value })} />
    </Form.Item>)}
  </Form>;
}

export function ConfigurationPanel({ draft, images, onDraft, onFiles, onRemove, onSize, onExpand }: Props) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const total = totalCount(draft);
  return <Flex vertical gap="middle">
    <section aria-label={t("sets.images")}>
      <Typography.Title level={5} style={{ marginTop: 0 }}>{t("sets.images")}</Typography.Title>
      <ImageDropZone variant="antd" multiple className="set-upload" disabled={images.length >= 6}
        ariaLabel={t("sets.upload")} onFiles={(files) => onFiles(files)}>
        <Flex vertical gap="small" align="center" style={{ padding: token.paddingXS }}>
          <Upload size={24} aria-hidden style={{ color: token.colorPrimary }} />
          <Typography.Text strong>{t("sets.upload")}</Typography.Text>
        </Flex>
      </ImageDropZone>
      <Typography.Paragraph type="secondary" style={{ marginTop: token.marginXS, fontSize: token.fontSizeSM }}>
        {t("sets.uploadHint")}
      </Typography.Paragraph>
      {images.length > 0 && <Image.PreviewGroup><div className="set-upload-list">
        {images.map((image, index) => <Card size="small" key={image.id} styles={{ body: { padding: token.paddingXS } }}>
          <Image src={image.url} alt={index === 0 ? t("sets.original") : t("sets.reference", { number: index })}
            width="100%" height={78} style={{ objectFit: "contain" }} />
          <Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>
            {index === 0 ? t("sets.original") : t("sets.reference", { number: index })}
          </Typography.Text>
          <Flex justify="space-between" align="center" gap={4}>
            <ImageDropZone variant="antd" className="set-replace" ariaLabel={t("sets.replace", { name: image.file.name })}
              onFiles={(files) => onFiles(files, image.id)}><Upload size={14} aria-hidden /></ImageDropZone>
            <Button type="text" size="small" danger icon={<Trash2 size={14} aria-hidden />}
              aria-label={t("sets.remove", { name: image.file.name })} onClick={() => onRemove(image.id)} />
          </Flex>
        </Card>)}
      </div></Image.PreviewGroup>}
    </section>
    <Card size="small" title={t("sets.info")} extra={<Button type="text" size="small" onClick={onExpand}
      icon={<Expand size={14} aria-hidden />}>{t("sets.expand")}</Button>}>
      <Form layout="vertical">
        <div className="set-form-pair">
          <Form.Item label={t("sets.platform")} htmlFor="set-platform">
            <Select id="set-platform" value={draft.platform} onChange={(platform) => onDraft({ ...draft, platform })}
              options={["TikTok Shop", "Shopee", "Lazada"].map((value) => ({ value, label: value }))} />
          </Form.Item>
          <Form.Item label={t("sets.language")} htmlFor="set-language">
            <Select id="set-language" value={draft.language} onChange={(language) => onDraft({ ...draft, language })}
              options={LANGUAGES.map((value) => ({ value, label: t(`sets.language.${value}`) }))} />
          </Form.Item>
        </div>
        <Form.Item label={t("sets.category")}><Typography.Text>{t("sets.categoryValue")}</Typography.Text></Form.Item>
      </Form>
      <Typography.Paragraph type="secondary" style={{ fontSize: token.fontSizeSM }}>{t("sets.languageHint")}</Typography.Paragraph>
      <Tooltip title={t("sets.unavailable")}><span><Button block disabled icon={<WandSparkles size={16} aria-hidden />}>
        {t("sets.analyze")}</Button></span></Tooltip>
      <Collapse ghost style={{ marginTop: token.marginSM }} items={[{
        key: "info", label: t("sets.info"), children: <>
          <Typography.Paragraph type="secondary">{t("sets.unknown")}</Typography.Paragraph>
          <InformationFields value={draft.info} onChange={(info) => onDraft({ ...draft, info })} />
        </>,
      }]} />
    </Card>
    {(["main", "detail"] as const).map((group) => <Card key={group} size="small" title={t(`sets.${group}`)}
      extra={<Switch checked={draft.groups[group]} aria-label={t("sets.enableGroup", { group: t(`sets.${group}`) })}
        onChange={(enabled) => onDraft({ ...draft, groups: { ...draft.groups, [group]: enabled } })} />}>
      <Flex vertical gap="middle">
        {KINDS.filter((kind) => groupOf(kind) === group).map((kind) => {
          const current = draft.types[kind];
          const label = t(`sets.kind.${kind}`);
          const enabled = draft.groups[group] && current.enabled;
          const changeCount = (delta: number) => onDraft({ ...draft, types: { ...draft.types, [kind]: { ...current, count: current.count + delta } } });
          return <Flex key={kind} align="center" justify="space-between" gap="small">
            <Checkbox checked={current.enabled} disabled={!draft.groups[group]}
              onChange={(e) => onDraft({ ...draft, types: { ...draft.types, [kind]: { ...current, enabled: e.target.checked } } })}>{label}</Checkbox>
            <Space.Compact aria-label={t("sets.countLabel", { kind: label })}>
              <Button size="small" icon={<Minus size={14} aria-hidden />} disabled={!enabled || current.count <= 1}
                aria-label={t("sets.decrease", { kind: label })} onClick={() => changeCount(-1)} />
              <Typography.Text className="set-count" style={{ borderBlock: `1px solid ${token.colorBorder}`, color: enabled ? token.colorText : token.colorTextDisabled }}>
                {current.count}
              </Typography.Text>
              <Button size="small" icon={<Plus size={14} aria-hidden />} disabled={!enabled || total >= 10}
                aria-label={t("sets.increase", { kind: label })} onClick={() => changeCount(1)} />
            </Space.Compact>
          </Flex>;
        })}
        <Button block icon={<SlidersHorizontal size={14} aria-hidden />} onClick={() => onSize(group)} disabled={!draft.groups[group]}>
          {t("sets.sizeValue", { width: draft.sizes[group].width, height: draft.sizes[group].height,
            ratio: draft.sizes[group].ratio === "custom" ? t("sets.custom") : draft.sizes[group].ratio })}
        </Button>
      </Flex>
    </Card>)}
  </Flex>;
}
