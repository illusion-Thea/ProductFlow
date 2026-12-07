import { DEFAULT_LOCALE, translate, type Locale } from "../../lib/i18n";
import type { GalleryEntry } from "../../lib/types";

export function galleryEntrySizeLabel(entry: GalleryEntry, locale: Locale = DEFAULT_LOCALE): string {
  if (entry.actual_size && entry.size && entry.actual_size !== entry.size) {
    return translate(locale, "gallery.sizeActualRequested", { actual: entry.actual_size, requested: entry.size });
  }
  return entry.actual_size ?? entry.size ?? translate(locale, "gallery.sizeUnknown");
}

export function formatGallerySavedAt(value: string, locale: Locale = DEFAULT_LOCALE): string {
  // Legacy SQLite responses may omit the timezone; stored gallery timestamps are UTC.
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  const savedAt = new Date(normalized);
  if (Number.isNaN(savedAt.getTime())) return "--";
  return new Intl.DateTimeFormat(locale, {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  }).format(savedAt);
}

export const GALLERY_BATCH_LIMIT = 500;
export type GalleryView = "groups" | "all" | "unassigned";
export interface GallerySkuGroup { sku: string; entries: GalleryEntry[] }

export function groupGalleryEntries(entries: GalleryEntry[]): GallerySkuGroup[] {
  const groups = new Map<string, GalleryEntry[]>();
  for (const entry of entries) {
    if (entry.sku === null) continue;
    const group = groups.get(entry.sku);
    if (group) group.push(entry);
    else groups.set(entry.sku, [entry]);
  }
  // The API is ordered by saved time; preserve that order for groups and their covers.
  return Array.from(groups, ([sku, items]) => ({ sku, entries: items }));
}

export function selectedGalleryEntries(entries: GalleryEntry[], selected: ReadonlySet<string>): GalleryEntry[] {
  return entries.filter(entry => selected.has(entry.id));
}
