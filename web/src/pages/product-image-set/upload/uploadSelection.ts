import type { UploadRequestState } from "./types";

export const MAX_UPLOAD_ASSETS = 6;
export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
export const COMPRESSION_CONFIRM_BYTES = 10 * 1024 * 1024;

interface UploadFileCandidate {
  name: string;
  type: string;
  size: number;
}

export interface UploadSelectionRejection {
  name: string;
  reason: "invalidType" | "emptyFile" | "tooLarge" | "capacity" | "replacementCount";
}

export function uploadNeedsCompressionConfirmation(files: readonly Pick<UploadFileCandidate, "size">[]): boolean {
  return files.some((file) => file.size > COMPRESSION_CONFIRM_BYTES);
}

function boundedLimit(value: number | undefined, ceiling: number): number {
  if (value === undefined) return ceiling;
  return Number.isFinite(value) ? Math.max(0, Math.min(ceiling, Math.floor(value))) : 0;
}

export function uploadLimits(maxAssets?: number, maxBytes?: number) {
  return {
    maxAssets: boundedLimit(maxAssets, MAX_UPLOAD_ASSETS),
    maxBytes: boundedLimit(maxBytes, MAX_UPLOAD_BYTES),
  };
}

export function uploadAvailability({
  imageCount, maxAssets, disabled = false, busy = false, request,
}: {
  imageCount: number;
  maxAssets: number;
  disabled?: boolean;
  busy?: boolean;
  request?: UploadRequestState;
}) {
  const pending = request?.status === "processing" || request?.status === "unknown";
  const pendingCount = pending && !request.replaceId ? request.fileNames.length : 0;
  const available = Math.max(0, maxAssets - imageCount - pendingCount);
  const locked = disabled || busy || pending;
  return { locked, pendingCount, available, canAdd: !locked && available > 0 };
}

/** Advisory selection checks; the API still validates decoded content and runtime limits. */
export function selectUploadFiles<T extends UploadFileCandidate>(
  files: readonly T[],
  { available, maxBytes, replacing = false }: { available: number; maxBytes: number; replacing?: boolean },
): { accepted: T[]; rejected: UploadSelectionRejection[] } {
  const accepted: T[] = [];
  const rejected: UploadSelectionRejection[] = [];
  const capacity = replacing ? 1 : Math.max(0, Math.floor(available));
  for (const file of files) {
    let reason: UploadSelectionRejection["reason"] | undefined;
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) reason = "invalidType";
    else if (!Number.isFinite(file.size) || file.size <= 0) reason = "emptyFile";
    else if (file.size > maxBytes) reason = "tooLarge";
    else if (accepted.length >= capacity) reason = replacing ? "replacementCount" : "capacity";
    if (reason) rejected.push({ name: file.name, reason });
    else accepted.push(file);
  }
  return { accepted, rejected };
}

export function formatUploadBytes(value: number): string {
  const size = Math.max(0, value);
  const unit = size >= 1024 * 1024 ? "MiB" : size >= 1024 ? "KiB" : "B";
  const divisor = unit === "MiB" ? 1024 * 1024 : unit === "KiB" ? 1024 : 1;
  return `${new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(size / divisor)} ${unit}`;
}
