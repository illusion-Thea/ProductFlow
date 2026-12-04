import { cloneElement, isValidElement, useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Button, Drawer, Empty, Flex, Image, Tag, Tooltip, Typography, theme } from "antd";
import { ImageIcon, Maximize2, PanelRightOpen, X } from "lucide-react";
import { useI18n } from "../../lib/preferences";
import { uploadT } from "./upload/messages";

function previewAction(node: ReactNode, label: string) {
  return isValidElement<{ "aria-label"?: string; title?: string }>(node)
    ? cloneElement(node, { "aria-label": label, title: label }) : node;
}

export function ImageWorkbench({ toolbar, notices, stage, editor, count, slots, editorRequest, editorTitle }: {
  toolbar: ReactNode; notices?: ReactNode; stage: ReactNode; editor?: ReactNode; count: number;
  editorRequest?: number; editorTitle?: string;
  slots: (openEditor: () => void) => ReactNode;
}) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const root = useRef<HTMLElement>(null);
  const [compact, setCompact] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => { if (editorRequest) setOpen(true); }, [editorRequest]);
  useEffect(() => {
    if (!root.current) return;
    const observer = new ResizeObserver(([entry]) => setCompact(entry.contentRect.width < 840));
    observer.observe(root.current);
    return () => observer.disconnect();
  }, []);
  return <section ref={root} className="set-results set-image-workbench" aria-label={t("sets.workspace.title")}
    style={{ "--set-border": token.colorBorderSecondary, "--set-surface": token.colorBgContainer,
      "--set-stage": token.colorFillAlter, "--set-muted": token.colorTextSecondary,
      "--set-radius": `${token.borderRadiusLG}px` } as CSSProperties}>
    <header className="set-workbench-toolbar">
      <Typography.Title level={4} style={{ margin: 0 }}>{t("sets.workspace.title")}</Typography.Title>
      <div className="set-workbench-tools">{toolbar}</div>
      {compact && editor && <Button icon={<PanelRightOpen size={16} aria-hidden />} onClick={() => setOpen(true)}>
        {editorTitle ?? t("sets.workspace.openEditor")}</Button>}
    </header>
    <div className="set-workbench-notices">{notices}</div>
    <div className={`set-workbench-body${compact ? " is-compact" : ""}`}>
      <div className="set-workbench-main">
        {stage}
        <nav className="set-filmstrip" aria-label={t("sets.workspace.slots")}>
          <Typography.Text strong className="set-filmstrip-label">{t("sets.workspace.slotCount", { count })}</Typography.Text>
          <div className="set-filmstrip-track">{slots(() => setOpen(true))}</div>
        </nav>
      </div>
      {!compact && editor}
      {compact && editor && <Drawer open={open} onClose={() => setOpen(false)} title={editorTitle ?? t("sets.slot.title")}
        size={340} getContainer={false} rootStyle={{ position: "absolute" }}
        styles={{ body: { padding: 0 }, wrapper: { maxWidth: "100%" } }}>
        {editor}
      </Drawer>}
    </div>
  </section>;
}

export function SlotTile({ title, selected, status, color, image, onClick }: {
  title: string; selected: boolean; status: string; color?: string; image?: string; onClick: () => void;
}) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!selected || !button.current?.parentElement) return;
    const element = button.current;
    const track = element.parentElement!;
    const left = element.offsetLeft - track.offsetLeft;
    if (left < track.scrollLeft) track.scrollTo({ left });
    else if (left + element.offsetWidth > track.scrollLeft + track.clientWidth)
      track.scrollTo({ left: left + element.offsetWidth - track.clientWidth });
  }, [selected]);
  return <button ref={button} type="button" className="set-slot-tile" onClick={onClick} aria-pressed={selected}
    aria-label={`${t("sets.slot.open")} ${title}`} style={{ background: selected ? token.colorPrimaryBg : token.colorBgContainer,
      color: token.colorText, borderColor: selected ? token.colorPrimary : token.colorBorderSecondary }}>
    <span className="set-slot-thumb" style={{ background: token.colorFillAlter }}>
      {image ? <img src={image} alt="" /> : <ImageIcon size={24} strokeWidth={1.3} aria-hidden />}
    </span>
    <span className="set-slot-summary"><strong>{title}</strong><span className="set-slot-status">
      <span className="set-status-dot" style={{ background: color ?? token.colorTextQuaternary }} />{status}</span></span>
  </button>;
}

export function ImageStage({ title, width, height, src, reference = false, hint, status, footer, onPreview, toolbar }: {
  title: string; width: number; height: number; src?: string; reference?: boolean; hint?: ReactNode;
  status?: ReactNode; footer?: ReactNode; onPreview?: () => void; toolbar?: ReactNode;
}) {
  const { t } = useI18n();
  const [preview, setPreview] = useState(false);
  const previewTrigger = useRef<HTMLButtonElement>(null);
  return <div className="set-image-stage">
    <header className="set-image-stage-heading">
      <Flex align="center" gap="small" wrap><Typography.Title level={5} style={{ margin: 0 }}>{title}</Typography.Title>
        <Tag>{width} × {height}</Tag>{status}</Flex>
      {src && <Tooltip title={t("sets.workspace.expand")}><Button ref={previewTrigger} aria-label={t("sets.workspace.expand")}
        icon={<Maximize2 size={16} aria-hidden />} onClick={() => { onPreview?.(); setPreview(true); }} /></Tooltip>}
    </header>
    {toolbar}
    <div className="set-image-viewport">
      {reference && src && <Tag className="set-reference-label">{t("sets.workspace.reference")}</Tag>}
      {src ? <Image className="set-stage-image" src={src} alt={`${t(reference ? "sets.workspace.reference" : "sets.generation.preview")} ${title}`}
        preview={{ open: preview, cover: t("sets.workspace.expand"), closeIcon: <span role="img" aria-label={uploadT("closePreview")}><X aria-hidden /></span>,
          afterOpenChange: (open) => { if (!open) previewTrigger.current?.focus(); },
          actionsRender: (node, { icons }) => cloneElement(node, undefined,
            previewAction(icons.flipYIcon, uploadT("flipVertical")), previewAction(icons.flipXIcon, uploadT("flipHorizontal")),
            previewAction(icons.rotateLeftIcon, uploadT("rotateLeft")), previewAction(icons.rotateRightIcon, uploadT("rotateRight")),
            previewAction(icons.zoomOutIcon, uploadT("zoomOut")), previewAction(icons.zoomInIcon, uploadT("zoomIn"))),
          onOpenChange: (value) => {
          if (value) onPreview?.(); setPreview(value);
        } }} /> : <Empty image={<ImageIcon size={56} strokeWidth={1} aria-hidden />} description={hint ?? t("sets.workspace.pending")} />}
    </div>
    {src && hint && <div className="set-image-caption">{hint}</div>}
    {footer && <div className="set-image-actions">{footer}</div>}
  </div>;
}
