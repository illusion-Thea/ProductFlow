import { cloneElement, isValidElement, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Button, Image, Typography, theme } from "antd";
import { Eye, Trash2, X } from "lucide-react";
import { uploadT } from "./messages";
import { formatUploadBytes } from "./uploadSelection";
import type { UploadImage } from "./types";
import "./uploadThumbnails.css";

const THUMBNAIL_SIZE = 80;

function labeledPreviewAction(node: ReactNode, label: string): ReactNode {
  // Localize the render API's existing buttons without replacing their handlers or disabled state.
  return isValidElement<{ "aria-label"?: string; title?: string }>(node)
    ? cloneElement(node, { "aria-label": label, title: label }) : node;
}

function imageMetadata(image: UploadImage): string {
  const hasBytes = (value: number | undefined): value is number => value !== undefined && Number.isFinite(value) && value >= 0;
  const parts = [uploadT("fileName", { name: image.name })];
  if (hasBytes(image.originalBytes) && hasBytes(image.processedBytes)) {
    parts.push(uploadT("sizes", { original: formatUploadBytes(image.originalBytes), processed: formatUploadBytes(image.processedBytes) }));
  } else if (hasBytes(image.originalBytes)) parts.push(uploadT("originalSize", { size: formatUploadBytes(image.originalBytes) }));
  else if (hasBytes(image.processedBytes)) parts.push(uploadT("processedSize", { size: formatUploadBytes(image.processedBytes) }));
  if (image.width && image.height && Number.isFinite(image.width) && Number.isFinite(image.height) && image.width > 0 && image.height > 0) {
    parts.push(uploadT("dimensions", { width: image.width, height: image.height }));
  }
  return parts.join("；");
}

export function UploadImageThumbnails({ images, locked, onRemove, onPreviewFocusFallback, previewBlocked = false }: {
  images: readonly UploadImage[];
  locked: boolean;
  onRemove: (id: string) => void;
  onPreviewFocusFallback: () => void;
  previewBlocked?: boolean;
}) {
  const { token } = theme.useToken();
  const descriptionId = useId();
  const regionRef = useRef<HTMLDivElement>(null);
  const previewButtons = useRef(new Map<string, HTMLElement>());
  const triggerRef = useRef<HTMLElement | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const previewIndex = images.findIndex((image) => image.id === previewId);
  const previewOpen = !previewBlocked && previewId !== null && previewIndex >= 0;

  const restorePreviewFocus = (open: boolean) => {
    if (open) return;
    if (previewBlocked) { triggerRef.current = null; return; }
    const trigger = triggerRef.current;
    if (trigger?.isConnected) trigger.focus();
    else {
      const first = images[0] && previewButtons.current.get(images[0].id);
      if (first) first.focus();
      else onPreviewFocusFallback();
    }
    triggerRef.current = null;
  };

  useEffect(() => {
    // External removal can interrupt the enter animation before afterOpenChange fires.
    // The preview is already closed and its focus trap released when the id is absent.
    if (previewId !== null && (previewIndex < 0 || previewBlocked)) {
      setPreviewId(null);
      if (!previewBlocked) restorePreviewFocus(false);
    }
  }, [previewId, previewIndex, previewBlocked]);

  return <div className="product-image-upload-thumbnails" ref={regionRef} tabIndex={-1} aria-label={uploadT("thumbnails")}>
    {images.length > 0 && <ul className="set-upload-grid" aria-label={uploadT("thumbnails")} style={{
      gridTemplateColumns: `repeat(auto-fit, ${THUMBNAIL_SIZE}px)`,
      maxWidth: THUMBNAIL_SIZE * 3 + token.marginXXS * 2,
      padding: 0,
      gap: `${token.marginSM}px ${token.marginXXS}px`,
    }}>
      {images.map((image, index) => {
        const metadata = imageMetadata(image);
        const caption = index === 0 ? uploadT("original") : uploadT("reference", { number: index });
        const metadataId = `${descriptionId}-${index}`;
        return <li className="set-upload-tile" key={image.id} title={metadata}>
          <div className="product-image-upload-thumb-frame" style={{ borderRadius: token.borderRadiusSM }}>
            <Image src={image.url} alt={image.name} width={THUMBNAIL_SIZE} height={THUMBNAIL_SIZE}
              preview={false} style={{ objectFit: "contain" }} />
            <div className="product-image-upload-thumb-actions" style={{ background: token.colorBgMask }}>
              <Button type="text" size="small" disabled={previewBlocked} className="product-image-upload-thumb-action" icon={<Eye size={15} aria-hidden />}
                style={{ color: token.colorTextLightSolid, background: token.colorBgMask }}
                aria-label={uploadT("preview", { name: image.name })} aria-describedby={metadataId}
                ref={(button) => { if (button) previewButtons.current.set(image.id, button); else previewButtons.current.delete(image.id); }}
                onClick={(event) => { triggerRef.current = event.currentTarget; setPreviewId(image.id); }} />
              <Button type="text" size="small" className="product-image-upload-thumb-action" disabled={locked}
                icon={<Trash2 size={15} aria-hidden />} style={{ color: token.colorTextLightSolid, background: token.colorBgMask }}
                aria-label={uploadT("remove", { name: image.name })}
                onClick={() => { if (!locked) onRemove(image.id); }} />
            </div>
          </div>
          <Typography.Text className="product-image-upload-thumb-caption" style={{ fontSize: token.fontSizeSM }}>
            {caption}
          </Typography.Text>
          <span id={metadataId} className="product-image-upload-thumb-description">{metadata}</span>
        </li>;
      })}
    </ul>}
    <Image.PreviewGroup items={images.map((image) => ({ src: image.url, alt: image.name }))}
      classNames={{ popup: { root: "product-image-upload-preview" } }}
      styles={{ popup: { mask: { backgroundColor: "rgba(0, 0, 0, 0.75)" } } }}
      preview={{
        open: previewOpen,
        current: Math.max(0, previewIndex),
        onOpenChange: (open) => { if (!open) setPreviewId(null); },
        onChange: (index) => setPreviewId(images[index]?.id ?? null),
        afterOpenChange: restorePreviewFocus,
        focusTrap: true,
        mask: { closable: true },
        closeIcon: <span role="img" aria-label={uploadT("closePreview")}><X aria-hidden /></span>,
        actionsRender: (node, { icons }) => cloneElement(node, undefined,
          labeledPreviewAction(icons.prevIcon, uploadT("previousImage")),
          labeledPreviewAction(icons.nextIcon, uploadT("nextImage")),
          labeledPreviewAction(icons.flipYIcon, uploadT("flipVertical")),
          labeledPreviewAction(icons.flipXIcon, uploadT("flipHorizontal")),
          labeledPreviewAction(icons.rotateLeftIcon, uploadT("rotateLeft")),
          labeledPreviewAction(icons.rotateRightIcon, uploadT("rotateRight")),
          labeledPreviewAction(icons.zoomOutIcon, uploadT("zoomOut")),
          labeledPreviewAction(icons.zoomInIcon, uploadT("zoomIn"))),
      }} />
  </div>;
}
