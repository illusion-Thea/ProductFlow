import type { ImageSetExports, ImageSetExportSize } from "./imageSetExportTypes";

export const EXPORT_SIZES: readonly ImageSetExportSize[] = [800, 1200];
const object = (v: unknown): v is Record<string, unknown> => Boolean(v && typeof v === "object" && !Array.isArray(v));
const hash = (v: unknown) => typeof v === "string" && /^[a-f0-9]{64}$/.test(v);
const positive = (v: unknown) => typeof v === "number" && Number.isSafeInteger(v) && v > 0;
export function isImageSetExports(value: unknown, root: string, composite: string): value is ImageSetExports {
  if (!object(value) || value.image_set_id !== root || value.composite_id !== composite || !hash(value.source_sha256)
    || !Array.isArray(value.variants) || value.variants.length !== 2) return false;
  const variants = value.variants;
  return EXPORT_SIZES.every((size) => {
    const matches = variants.filter((v: unknown) => object(v) && v.spec_id === size);
    if (matches.length !== 1) return false;
    const v: unknown = matches[0];
    if (!object(v)) return false;
    if (v.status === "not_prepared") return v.file === null && v.reason === null;
    if (v.status === "unavailable" || v.status === "failed") return v.file === null && typeof v.reason === "string" && Boolean(v.reason);
    if (v.status !== "ready" || v.reason !== null || !object(v.file)) return false;
    const file = v.file;
    const prefix = `/api/image-sets/${root}/composites/${composite}/exports/${file.id}`;
    return typeof file.id === "string" && /^[a-f0-9-]{36}$/.test(file.id)
      && file.width === size && file.height === size && positive(file.byte_size) && Number(file.byte_size) <= 25 * 1024 * 1024
      && hash(file.sha256) && file.preview_url === `${prefix}/content` && file.download_url === `${prefix}/download`
      && file.filename === `image-set-${composite}-${size}x${size}.png`;
  });
}

export function selectedExportFiles(result: ImageSetExports, sizes: readonly ImageSetExportSize[]) {
  if (!sizes.length || new Set(sizes).size !== sizes.length) return null;
  const files = sizes.map((size) => result.variants.find((option) => option.spec_id === size));
  return files.every((option) => option?.status === "ready" && option.file) ? files.map((option) => option!.file!) : null;
}
