export type ImageSetExportSize = 800 | 1200;
export interface ImageSetExportFile {
  id: string; width: number; height: number; byte_size: number; sha256: string;
  preview_url: string; download_url: string; filename: string;
}
export interface ImageSetExportOption {
  spec_id: ImageSetExportSize; status: "not_prepared" | "ready" | "unavailable" | "failed";
  reason: string | null; file: ImageSetExportFile | null;
}
export interface ImageSetExports {
  image_set_id: string; composite_id: string; source_sha256: string; variants: ImageSetExportOption[];
}
