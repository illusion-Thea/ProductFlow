import { useId, useRef, useState, type DragEvent, type Ref } from "react";
import { Alert, Button, Flex, Typography, Upload as AntUpload, theme } from "antd";
import { RotateCcw, Upload } from "lucide-react";
import { uploadT } from "./messages";
import { UploadSourceDialog } from "./UploadSourceDialog";
import { UploadImageThumbnails } from "./UploadImageThumbnails";
import { UploadSelectionDialogs } from "./UploadSelectionDialogs";
import { formatUploadBytes, selectUploadFiles, uploadAvailability, uploadLimits, uploadNeedsCompressionConfirmation, type UploadSelectionRejection } from "./uploadSelection";
import type { ProductImageUploadPanelProps, UploadImageSource } from "./types";
import "./uploadSurface.css";

function LocalUploadButton({ label, disabled, onFiles, buttonRef }: {
  label: string;
  disabled: boolean;
  onFiles: (files: File[]) => void;
  buttonRef: Ref<HTMLButtonElement>;
}) {
  return <AntUpload className="set-upload product-image-upload-local" accept="image/png,image/jpeg,image/webp"
    multiple disabled={disabled} showUploadList={false} hasControlInside
    beforeUpload={(file, files) => {
      // Ant Design calls once per file; forward each selected batch only once.
      if (file === files[0]) onFiles(files);
      return AntUpload.LIST_IGNORE;
    }}>
    <Button ref={buttonRef} type="primary" block disabled={disabled} icon={<Upload size={14} aria-hidden />}>{label}</Button>
  </AntUpload>;
}

interface PendingSelection {
  files: File[];
  replaceId?: string;
}

export function ProductImageUploadPanel({
  images, onFiles, onRemove, onClear, clearing = false, disabled = false, busy = false, disabledReason,
  maxAssets, maxBytes, request, onRetry, onDiscard, onResolve,
}: ProductImageUploadPanelProps) {
  const { token } = theme.useToken();
  const titleId = useId();
  const panelRef = useRef<HTMLElement>(null);
  const uploadButtonRef = useRef<HTMLButtonElement>(null);
  const [source, setSource] = useState<UploadImageSource | null>(null);
  const [selectionErrors, setSelectionErrors] = useState<UploadSelectionRejection[]>([]);
  const [pendingSelection, setPendingSelection] = useState<PendingSelection | null>(null);
  const limits = uploadLimits(maxAssets, maxBytes);
  const operationBusy = busy || clearing;
  const { locked, pendingCount, available, canAdd } = uploadAvailability({
    imageCount: images.length, maxAssets: limits.maxAssets, disabled, busy: operationBusy, request,
  });
  const processing = request?.status === "processing";
  const failed = request?.status === "failed";
  const unknown = request?.status === "unknown";
  const errorDetail = failed || unknown ? request.error : undefined;
  const failedItems = failed ? request.items : undefined;
  const lockReason = disabledReason || uploadT(clearing ? "clearing" : operationBusy ? "busy" : "locked");
  const currentSelection = pendingSelection ? selectUploadFiles(pendingSelection.files, {
    available, maxBytes: limits.maxBytes, replacing: pendingSelection.replaceId !== undefined,
  }) : undefined;
  const missingReplacement = pendingSelection?.replaceId !== undefined && !images.some((image) => image.id === pendingSelection.replaceId);
  const confirmationBlockedReason = !pendingSelection ? undefined
    : locked ? lockReason
    : missingReplacement ? uploadT("missingReplacement")
    : currentSelection?.rejected.length ? uploadT("selectionChanged") : undefined;

  const chooseFiles = (files: File[], replaceId?: string) => {
    if (locked) return;
    if (replaceId !== undefined && !images.some((image) => image.id === replaceId)) return;
    const selection = selectUploadFiles(files, { available, maxBytes: limits.maxBytes, replacing: replaceId !== undefined });
    setSelectionErrors(selection.rejected);
    if (!selection.accepted.length) return;
    if (uploadNeedsCompressionConfirmation(selection.accepted)) {
      setPendingSelection({ files: selection.accepted, replaceId });
    } else onFiles(selection.accepted, replaceId);
  };

  const confirmSelection = () => {
    if (!pendingSelection || confirmationBlockedReason || !currentSelection?.accepted.length) return;
    const { replaceId } = pendingSelection;
    setPendingSelection(null);
    // Pass original bytes only. Closing confirmation is not an upload success receipt.
    onFiles(currentSelection.accepted, replaceId);
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    // React portals bubble through their owner; a drop on full-screen preview is not a drop on this surface.
    if (!(event.target instanceof Node) || !event.currentTarget.contains(event.target)) return;
    if (canAdd && limits.maxBytes > 0) chooseFiles(Array.from(event.dataTransfer.files));
  };

  return <section ref={panelRef} tabIndex={-1} aria-labelledby={titleId} aria-busy={processing || operationBusy}>
    <Flex vertical gap="small">
      <Flex justify="space-between" align="baseline" wrap gap="small">
        <Typography.Title id={titleId} level={5} style={{ margin: 0 }}>{uploadT("title")}</Typography.Title>
        <Typography.Text type="secondary" aria-live="polite">{uploadT("count", { count: images.length, max: limits.maxAssets })}</Typography.Text>
      </Flex>
      <div className={`product-image-upload-surface ${images.length ? "product-image-upload-populated" : "product-image-upload-empty"}`}
        role="group" aria-label={uploadT("uploadRegion")}
        onDragOverCapture={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = canAdd ? "copy" : "none"; }}
        onDropCapture={handleDrop} style={{
          padding: images.length ? token.paddingXS : token.paddingSM,
          background: token.colorFillQuaternary, borderRadius: token.borderRadius,
          border: images.length ? undefined : `1px dashed ${token.colorBorder}`,
        }}>
        <Flex vertical gap="small">
          <UploadImageThumbnails images={images} locked={locked} onRemove={onRemove} previewBlocked={processing}
            onPreviewFocusFallback={() => {
              const button = uploadButtonRef.current;
              (button && !button.disabled ? button : panelRef.current)?.focus();
            }} />
          {images.length > 0 ? <Flex gap={token.marginXXS} align="center">
            <div style={{ flex: 1, minWidth: 0 }}>
              <LocalUploadButton buttonRef={uploadButtonRef} label={uploadT("uploadMore", { count: limits.maxAssets })}
                disabled={!canAdd || limits.maxBytes === 0} onFiles={chooseFiles} />
            </div>
            <Button disabled={locked || !onClear} loading={clearing} onClick={() => { if (!locked) onClear?.(); }}>{uploadT("clear")}</Button>
          </Flex> : <>
            <LocalUploadButton buttonRef={uploadButtonRef} label={uploadT("localUpload")} disabled={!canAdd || limits.maxBytes === 0} onFiles={chooseFiles} />
            <div className="product-image-upload-sources" style={{ gap: token.marginXS }}>
              <Button onClick={() => setSource("gallery")} style={{ fontSize: token.fontSizeSM }}>{uploadT("chooseGallery")}</Button>
              <Button onClick={() => setSource("products")} style={{ fontSize: token.fontSizeSM }}>{uploadT("chooseProducts")}</Button>
            </div>
            <Typography.Paragraph type="secondary" style={{ margin: 0, fontSize: token.fontSizeSM, textAlign: "center" }}>
              {uploadT("limitsHint", { size: formatUploadBytes(limits.maxBytes), count: limits.maxAssets })}
              <br />{uploadT("formatsHint")}
            </Typography.Paragraph>
          </>}
        </Flex>
      </div>
      {!locked && available === 0 && <Typography.Text type="secondary">{uploadT("full")}</Typography.Text>}
      {pendingCount > 0 && <Typography.Text type="secondary">{uploadT("pendingCount", { count: pendingCount })}</Typography.Text>}
      {(disabled || (operationBusy && !processing)) && <Alert type="info" showIcon role="status" title={lockReason} />}
      {selectionErrors.length > 0 && <Alert type="warning" showIcon role="alert"
        title={uploadT("invalidSelection")}
        closable={{ "aria-label": uploadT("dismissError"), onClose: () => setSelectionErrors([]) }}
        description={<ul style={{ margin: 0, paddingInlineStart: token.paddingMD, maxHeight: 160, overflow: "auto" }}>
          {selectionErrors.map((error, index) => <li key={`${index}-${error.name}`} style={{ overflowWrap: "anywhere" }}>
            {error.name}：{uploadT(error.reason, { size: formatUploadBytes(limits.maxBytes), count: limits.maxAssets })}
          </li>)}
        </ul>} />}
      {(failed || unknown) && <Alert type={failed ? "error" : "warning"}
        role="alert" title={uploadT(failed ? "failed" : "unknown")} showIcon
        description={<Flex vertical gap={4} style={{ overflowWrap: "anywhere" }}>
          {!failedItems?.length && request.fileNames.length > 0 && <span>{request.fileNames.join("、")}</span>}
          {errorDetail && <span>{errorDetail}</span>}
          {unknown && <span>{uploadT("unknownHint")}</span>}
          {failedItems?.map((item, index) => <Flex key={`${index}-${item.name}`} vertical gap={4}>
            <Typography.Text strong>{item.name}</Typography.Text>
            <span>{item.error || uploadT("notUploaded")}</span>
            {(onRetry || onDiscard) && <Flex gap="small" wrap>
              {onRetry && <Button size="small" disabled={disabled || operationBusy}
                aria-label={uploadT(item.error ? "retryItemName" : "continueItemName", { name: item.name })}
                onClick={() => onRetry(index)}>{uploadT(item.error ? "retryItem" : "continueItem")}</Button>}
              {onDiscard && <Button size="small" disabled={disabled || operationBusy}
                aria-label={uploadT("discardItemName", { name: item.name })}
                onClick={() => onDiscard(index)}>{uploadT("discardItem")}</Button>}
            </Flex>}
          </Flex>)}
          {failed && !failedItems?.length && (onRetry || onDiscard) && <Flex gap="small" wrap>
            {onRetry && <Button size="small" disabled={disabled || operationBusy} icon={<RotateCcw size={14} aria-hidden />}
              onClick={() => onRetry()}>{uploadT("retry")}</Button>}
            {onDiscard && <Button size="small" disabled={disabled || operationBusy} onClick={() => onDiscard()}>{uploadT("discard")}</Button>}
          </Flex>}
          {unknown && onResolve && <Button size="small" disabled={operationBusy} onClick={onResolve} style={{ alignSelf: "start" }}>
            {uploadT("resolve")}
          </Button>}
        </Flex>} />}
    </Flex>
    <UploadSourceDialog source={source} onClose={() => setSource(null)} />
    <UploadSelectionDialogs files={pendingSelection?.files ?? null} blockedReason={confirmationBlockedReason}
      processing={processing} onConfirm={confirmSelection} onCancel={() => setPendingSelection(null)} />
  </section>;
}
