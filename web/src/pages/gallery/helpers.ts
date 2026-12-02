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
