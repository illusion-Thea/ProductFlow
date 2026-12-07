import { Button, Card, Checkbox, Collapse, Flex, Form, Input, Select, Space, Switch, Tooltip, Typography, theme } from "antd";
import { Expand, Minus, Plus, SlidersHorizontal, WandSparkles } from "lucide-react";
import { useI18n } from "../../lib/preferences";
import { KINDS, LANGUAGES, MARKETS, groupOf, totalCount, type Draft, type Group, type LocalImage } from "./model";
import { ProductImageUploadPanel } from "./upload/ProductImageUploadPanel";
import type { ProductImageUploadPanelProps } from "./upload/types";

interface Props {
  draft: Draft; images: LocalImage[];
  onDraft: (draft: Draft) => void;
  onSize: (group: Group) => void; onExpand: () => void;
  disabled?: boolean; analysisDisabled?: boolean; onAnalyze: () => void;
  uploadKey: string; uploadProps: Omit<ProductImageUploadPanelProps, "images">;
  infoMaxLength?: number;
}
export function InformationFields({ value, onChange, idPrefix = "set-info", disabled = false, maxLength = 16000 }: {
  value: string; onChange: (info: string) => void; idPrefix?: string; disabled?: boolean; maxLength?: number;
}) {
  const { t } = useI18n();
  return <Form layout="vertical" disabled={disabled}>
    <Form.Item label={t("sets.info")} htmlFor={idPrefix}>
      <Input.TextArea id={idPrefix} value={value} autoSize={{ minRows: 10, maxRows: 28 }}
        status={[...value].length > maxLength ? "error" : undefined}
        placeholder={t("sets.infoPlaceholder")} onChange={(e) => onChange(e.target.value)} />
      <Typography.Text type={[...value].length > maxLength ? "danger" : "secondary"}>
        {t("sets.analysisLimit", { count: [...value].length, max: maxLength })}
      </Typography.Text>
    </Form.Item>
  </Form>;
}

export function ConfigurationPanel({ draft, images, onDraft, onSize, onExpand, onAnalyze,
  disabled = false, analysisDisabled = false, uploadKey, uploadProps, infoMaxLength = 16000 }: Props) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const total = totalCount(draft);
  return <Flex vertical gap="middle">
    <ProductImageUploadPanel key={uploadKey} {...uploadProps} images={images} />
    <Card size="small" title={t("sets.info")} extra={<Button type="text" size="small" onClick={onExpand} disabled={disabled}
      icon={<Expand size={14} aria-hidden />}>{t("sets.expand")}</Button>}>
      <Form layout="vertical" disabled={disabled}>
        <div className="set-form-pair">
          <Form.Item label={t("sets.platform")} htmlFor="set-platform">
            <Select id="set-platform" value={draft.platform} onChange={(platform) => onDraft({ ...draft, platform })}
              options={["TikTok Shop", "Shopee", "Lazada"].map((value) => ({ value, label: value }))} />
          </Form.Item>
          <Form.Item label={t("sets.market")} htmlFor="set-market">
            <Select id="set-market" value={draft.market ?? "ID"} onChange={(market) => onDraft({ ...draft, market })}
              options={MARKETS.map((value) => ({ value, label: t(`sets.market.${value}`) }))} />
          </Form.Item>
        </div>
        <div className="set-form-pair">
          <Form.Item label={t("sets.language")} htmlFor="set-language">
            <Select id="set-language" value={draft.language} onChange={(language) => onDraft({ ...draft, language })}
              options={LANGUAGES.map((value) => ({ value, label: t(`sets.language.${value}`) }))} />
          </Form.Item>
          <Form.Item label={t("sets.category")}><Typography.Text>{t("sets.categoryValue")}</Typography.Text></Form.Item>
        </div>
      </Form>
      <Typography.Paragraph type="secondary" style={{ fontSize: token.fontSizeSM }}>{t("sets.languageHint")}</Typography.Paragraph>
      <Form layout="vertical" disabled={disabled}>
        <Form.Item label={t("sets.supplement")} htmlFor="set-supplement">
          <Input.TextArea id="set-supplement" value={draft.user_supplementary_input} autoSize={{ minRows: 3, maxRows: 8 }}
            status={[...draft.user_supplementary_input].length > infoMaxLength ? "error" : undefined}
            placeholder={t("sets.supplementPlaceholder")}
            onChange={(e) => onDraft({ ...draft, user_supplementary_input: e.target.value })} />
          <Typography.Text type="secondary">{t("sets.analysisLimit", {
            count: [...draft.user_supplementary_input].length, max: infoMaxLength,
          })}</Typography.Text>
        </Form.Item>
      </Form>
      <Tooltip title={!images.length ? t("sets.needImage") : undefined}><span><Button block
        disabled={disabled || analysisDisabled || !images.length} onClick={onAnalyze} icon={<WandSparkles size={16} aria-hidden />}>
        {t("sets.analyze")}</Button></span></Tooltip>
      <Collapse ghost style={{ marginTop: token.marginSM }} items={[{
        key: "info", label: t("sets.info"), children: <>
          <Typography.Paragraph type="secondary">{t("sets.unknown")}</Typography.Paragraph>
          <InformationFields value={draft.product_info_text} disabled={disabled} maxLength={infoMaxLength}
            onChange={(product_info_text) => onDraft({ ...draft, product_info_text })} />
        </>,
      }]} />
    </Card>
    {(["main", "detail"] as const).map((group) => <Card key={group} size="small" title={t(`sets.${group}`)}
      extra={<Switch checked={draft.groups[group]} disabled={disabled} aria-label={t("sets.enableGroup", { group: t(`sets.${group}`) })}
        onChange={(enabled) => onDraft({ ...draft, groups: { ...draft.groups, [group]: enabled } })} />}>
      <Flex vertical gap="middle">
        {KINDS.filter((kind) => groupOf(kind) === group).map((kind) => {
          const current = draft.types[kind];
          const label = t(`sets.kind.${kind}`);
          const enabled = draft.groups[group] && current.enabled;
          const changeCount = (delta: number) => onDraft({ ...draft, types: { ...draft.types, [kind]: { ...current, count: current.count + delta } } });
          return <Flex key={kind} align="center" justify="space-between" gap="small">
            <Checkbox checked={current.enabled} disabled={disabled || !draft.groups[group]}
              onChange={(e) => onDraft({ ...draft, types: { ...draft.types, [kind]: { ...current, enabled: e.target.checked } } })}>{label}</Checkbox>
            <Space.Compact aria-label={t("sets.countLabel", { kind: label })}>
              <Button size="small" icon={<Minus size={14} aria-hidden />} disabled={disabled || !enabled || current.count <= 1}
                aria-label={t("sets.decrease", { kind: label })} onClick={() => changeCount(-1)} />
              <Typography.Text className="set-count" style={{ borderBlock: `1px solid ${token.colorBorder}`, color: enabled ? token.colorText : token.colorTextDisabled }}>
                {current.count}
              </Typography.Text>
              <Button size="small" icon={<Plus size={14} aria-hidden />} disabled={disabled || !enabled || total >= 10}
                aria-label={t("sets.increase", { kind: label })} onClick={() => changeCount(1)} />
            </Space.Compact>
          </Flex>;
        })}
        <Button block icon={<SlidersHorizontal size={14} aria-hidden />} onClick={() => onSize(group)} disabled={disabled || !draft.groups[group]}>
          {t("sets.sizeValue", { width: draft.sizes[group].width, height: draft.sizes[group].height,
            ratio: draft.sizes[group].ratio === "custom" ? t("sets.custom") : draft.sizes[group].ratio })}
        </Button>
      </Flex>
    </Card>)}
  </Flex>;
}
