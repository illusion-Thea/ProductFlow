import { useState, type CSSProperties } from "react";
import { Alert, Button, Checkbox, Drawer, Flex, Input, Segmented, Spin, Tabs, Tag, Typography, theme } from "antd";
import { ArrowDownToLine, ArrowUpRight, Check, ChevronLeft, ChevronRight, FileImage, FolderArchive, Maximize2, Pencil, ShieldCheck } from "lucide-react";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite } from "../../lib/types";
import type { ImageSetExportSize } from "../../lib/imageSetExportTypes";
import type { useImageSetExports } from "./useImageSetExports";
import "./resultInspector.css";

type ExportState = ReturnType<typeof useImageSetExports>;

export function ExportPreviewBar({ exports }: { exports: ExportState }) {
  const { t } = useI18n();
  return <div className="set-export-preview-bar"><Typography.Text type="secondary">{t("sets.export.previewLabel")}</Typography.Text>
    <Segmented<"original" | ImageSetExportSize> aria-label={t("sets.export.previewLabel")} value={exports.preview} disabled={exports.busy}
      onChange={(value) => exports.showPreview(value as "original" | ImageSetExportSize)} options={[
        { value: "original", label: t("sets.export.original") },
        ...exports.options.map((option) => ({ value: option.spec_id, label: `${option.spec_id} × ${option.spec_id}`,
          disabled: option.status === "unavailable" })),
      ]} />{exports.preparing.length > 0 && <Spin size="small" />}
  </div>;
}

function ExportPanel({ composite, exports }: { composite: ImageSetComposite; exports: ExportState }) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  return <><div className="set-delivery-body">
    <div className="set-delivery-section"><Typography.Text strong>{t("sets.export.specs")}</Typography.Text>
      <Typography.Text type="secondary">{t("sets.export.multiple")}</Typography.Text></div>
    {exports.query.isLoading && <Spin size="small" />}
    {exports.query.error && <Alert type="error" title={t("sets.export.loadFailed")}
      action={<Button size="small" onClick={() => void exports.query.refetch()}>{t("sets.generation.refresh")}</Button>} />}
    <div className="set-delivery-options">{exports.options.map((option) => {
      const checked = exports.selected.includes(option.spec_id);
      const unavailable = option.status === "unavailable";
      const preparing = exports.preparing.includes(option.spec_id);
      return <div key={option.spec_id} className="set-delivery-option" style={{
        borderColor: checked ? token.colorPrimary : token.colorBorderSecondary,
        background: checked ? token.colorPrimaryBg : token.colorBgContainer,
      }}><Checkbox checked={checked} disabled={unavailable || exports.busy} className="set-delivery-checkbox"
        onChange={(event) => exports.select(option.spec_id, event.target.checked)} aria-label={t("sets.export.specLabel", { size: option.spec_id })}>
        <span className="set-delivery-size">{option.spec_id} <span>×</span> {option.spec_id}<small>px</small></span>
        <span className="set-delivery-format" style={{ color: token.colorTextSecondary }}>{t("sets.export.png")}</span>
      </Checkbox>
      <div className="set-delivery-option-footer"><Typography.Text type={option.status === "failed" ? "danger" : "secondary"}>
        {preparing ? <Spin size="small" /> : option.status === "ready" ? <Check size={13} aria-hidden /> : null}
        {t(preparing ? "sets.export.preparing" : `sets.export.${option.status}`)}</Typography.Text>
        {option.status === "failed" ? <Button type="link" size="small" disabled={exports.busy} onClick={() => exports.retry(option.spec_id)}>{t("sets.export.retry")}</Button>
          : <Button type="link" size="small" disabled={unavailable || exports.busy} onClick={() => exports.showPreview(option.spec_id)}>
            {t(exports.preview === option.spec_id ? "sets.export.previewSelected" : "sets.export.preview")} <ArrowUpRight size={12} aria-hidden /></Button>}
      </div>{option.reason && <Typography.Text type="secondary" className="set-delivery-reason">{option.reason}</Typography.Text>}
      </div>;
    })}</div>
    <div className="set-delivery-section"><Typography.Text>{t("sets.export.selected", { count: exports.selected.length })}</Typography.Text>
      <Tag>{t(exports.selected.length === 2 ? "sets.export.zip" : exports.selected.length ? "sets.export.single" : "sets.export.choose")}</Tag></div>
    <div className="set-delivery-files" aria-label={t("sets.export.files")}>{exports.selected.length ? exports.selected.map((size) =>
      <div key={size}><FileImage size={18} aria-hidden /><span><strong>{size} × {size}.png</strong><small>
        {t("sets.generation.version", { version: composite.version_no })} · PNG</small></span></div>)
      : <Typography.Text type="secondary">{t("sets.export.chooseHint")}</Typography.Text>}</div>
    {exports.notice?.error && <Alert showIcon type="error" title={exports.notice.error} role="alert" />}
    {exports.notice?.success && <Alert showIcon type="success" title={exports.notice.success} role="status" />}
    <div className="set-delivery-source" style={{ background: token.colorFillAlter }}><div><Typography.Text strong>{t("sets.export.source")}</Typography.Text>
      <Typography.Text type="secondary">{composite.width} × {composite.height} px · PNG</Typography.Text></div>
      <Button type="text" title={t("sets.export.downloadOriginal")} aria-label={t("sets.export.downloadOriginal")} loading={exports.downloading}
        icon={<ArrowDownToLine size={17} aria-hidden />} onClick={() => void exports.downloadOriginal()} />
    </div>
  </div><div className="set-delivery-footer"><Button type="primary" size="large" block
    disabled={!exports.selected.length || exports.busy} loading={exports.preparing.length > 0}
    icon={exports.selected.length === 2 ? <FolderArchive size={17} aria-hidden /> : <ArrowDownToLine size={17} aria-hidden />} onClick={exports.download}>
    {t(!exports.selected.length ? "sets.export.choose" : exports.selected.length === 2 ? "sets.export.downloadZip" : "sets.export.download", { size: exports.selected[0] ?? "" })}</Button>
    <Typography.Text type="secondary" className="set-delivery-note"><ShieldCheck size={14} aria-hidden />{t("sets.export.assurance")}</Typography.Text>
  </div></>;
}

export function ResultInspector({ title, composite, exports, disabled, onEdit, onEditCopy, index, count, onPrevious, onNext }: {
  title: string; composite: ImageSetComposite; exports: ExportState; disabled: boolean; onEdit: () => void;
  onEditCopy?: () => void;
  index: number; count: number; onPrevious: () => void; onNext: () => void;
}) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const [expanded, setExpanded] = useState(false);
  return <aside className="set-result-inspector" aria-label={t("sets.export.inspector")} style={{ borderColor: token.colorBorderSecondary,
    background: token.colorBgContainer, "--set-inspector-border": token.colorBorderSecondary } as CSSProperties}>
    <header className="set-inspector-heading"><span className="set-inspector-icon" style={{ background: token.colorPrimaryBg, color: token.colorPrimary }}><FileImage size={21} aria-hidden /></span>
      <div><Typography.Title level={5} style={{ margin: 0 }}>{title}</Typography.Title><Typography.Text type="secondary">
        {t("sets.generation.version", { version: composite.version_no })} · {t("sets.slot.index", { index: index + 1, count })}</Typography.Text></div></header>
    <Tabs activeKey={exports.tab} onChange={(tab) => exports.setTab(tab as "copy" | "export")} className="set-inspector-tabs" items={[
      { key: "copy", label: t("sets.export.copyTab"), children: <>
        <div className="set-delivery-body"><Typography.Text type="secondary">{t("sets.export.currentContent")}</Typography.Text>
          <Flex justify="space-between" align="center"><label htmlFor="result-copy"><Typography.Text strong>{t("sets.export.copy")}</Typography.Text></label>
            <Tag>{t(`sets.language.${composite.language}`)}</Tag></Flex>
          <Input.TextArea id="result-copy" readOnly value={composite.copy} placeholder={t("sets.generation.copyEmpty")} rows={3} />
          <Flex justify="space-between" align="center"><label htmlFor="result-prompt"><Typography.Text strong>{t("sets.export.prompt")}</Typography.Text></label>
            <Button type="text" size="small" aria-label={t("sets.export.expandPrompt")} icon={<Maximize2 size={14} aria-hidden />} onClick={() => setExpanded(true)} /></Flex>
          <Input.TextArea id="result-prompt" readOnly value={composite.prompt} rows={8} />
          <Typography.Text type="secondary">{t("sets.export.contentHint")}</Typography.Text>
        </div><div className="set-delivery-footer">
          {onEditCopy && <Button block disabled={disabled} onClick={onEditCopy}>{t("sets.workspace.editText")}</Button>}
          <Button block icon={<Pencil size={15} aria-hidden />} disabled={disabled} onClick={onEdit}>{t(composite.render_mode === "native" ? "sets.export.edit" : "sets.revision.title")}</Button>
          <Button block type="primary" size="large" icon={<ArrowDownToLine size={17} aria-hidden />} onClick={() => exports.setTab("export")}>{t("sets.export.open")}</Button></div>
      </> },
      { key: "export", label: t("sets.export.exportTab"), children: <ExportPanel composite={composite} exports={exports} /> },
    ]} />
    <Flex justify="space-between" className="set-inspector-navigation"><Button type="text" disabled={index === 0} onClick={onPrevious} icon={<ChevronLeft size={14} aria-hidden />}>{t("sets.slot.previous")}</Button>
      <Button type="text" disabled={index >= count - 1} onClick={onNext} icon={<ChevronRight size={14} aria-hidden />}>{t("sets.slot.next")}</Button></Flex>
    <Drawer open={expanded} size={560} title={t("sets.export.expandPrompt")} onClose={() => setExpanded(false)}>
      <Typography.Paragraph style={{ whiteSpace: "pre-wrap" }}>{composite.prompt}</Typography.Paragraph></Drawer>
  </aside>;
}
