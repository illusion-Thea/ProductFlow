/** Display data supplied by the page; URLs and persisted state remain caller-owned. */
export interface UploadImage {
  id: string;
  name: string;
  url: string;
  originalBytes?: number;
  processedBytes?: number;
  width?: number;
  height?: number;
}

interface UploadRequestFiles {
  fileNames: readonly string[];
  replaceId?: string;
}

export interface UploadFailedItem {
  name: string;
  error?: string;
}

export type UploadRequestState =
  | { status: "idle" }
  | (UploadRequestFiles & { status: "processing" })
  | (UploadRequestFiles & { status: "failed"; error: string; items?: readonly UploadFailedItem[] })
  | (UploadRequestFiles & { status: "unknown"; error?: string });

export interface ProductImageUploadPanelProps {
  images: readonly UploadImage[];
  onFiles: (files: File[], replace?: string) => void;
  onRemove: (id: string) => void;
  /** The page serializes removals and stops on unknown/conflict; this callback is not a receipt. */
  onClear?: () => void;
  clearing?: boolean;
  disabled?: boolean;
  busy?: boolean;
  disabledReason?: string;
  maxAssets?: number;
  maxPixels?: number;
  request?: UploadRequestState;
  /** Retry/continue a definite failed queue item; omit index to retry all through the page. */
  onRetry?: (index?: number) => void;
  /** Discard only a definitely failed upload draft; never clears an uncertain receipt. */
  onDiscard?: (index?: number) => void;
  /** Resolve the original uncertain submission; must not create a new submission. */
  onResolve?: () => void;
}

export type UploadImageSource = "gallery" | "products";
