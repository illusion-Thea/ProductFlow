import { Alert, Button, DatePicker, Empty, Flex, Spin, Typography, theme, type GetProps } from "antd";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { GalleryImagePreviewDialog } from "../components/GalleryImagePreviewDialog";
import { PageHeader } from "../components/PageHeader";
import { api, ApiError } from "../lib/api";
import { useI18n } from "../lib/preferences";
import type { GalleryEntry } from "../lib/types";
import { GalleryCard } from "./gallery/GalleryCard";
import { formatGallerySavedAt, galleryEntrySizeLabel } from "./gallery/helpers";
import "./gallery/gallery.css";

type DateRange = GetProps<typeof DatePicker.RangePicker>["value"];

function metadataRows(entry: GalleryEntry, locale: ReturnType<typeof useI18n>["locale"], t: ReturnType<typeof useI18n>["t"]) {
  return [
    ["gallery.meta.size", galleryEntrySizeLabel(entry, locale)],
    ["gallery.meta.model", [entry.provider_name, entry.model_name].filter(Boolean).join(" / ") || t("common.unknown")],
    ["gallery.meta.session", entry.image_session_title],
    [
      "gallery.meta.candidate",
      entry.candidate_index != null && entry.candidate_count != null
        ? `${entry.candidate_index}/${entry.candidate_count}`
        : t("common.unknown"),
    ],
    ["gallery.meta.savedAtBeijing", formatGallerySavedAt(entry.created_at, locale)],
  ] as const;
}

export function GalleryPage() {
  const { token } = theme.useToken();
  const { locale, t } = useI18n();
  const [previewEntry, setPreviewEntry] = useState<GalleryEntry | null>(null);
  const [dateRange, setDateRange] = useState<DateRange>(null);
  const range = dateRange?.[0] && dateRange?.[1]
    ? { start_date: dateRange[0].format("YYYY-MM-DD"), end_date: dateRange[1].format("YYYY-MM-DD") }
    : undefined;
  const galleryQuery = useQuery({
    queryKey: ["gallery", range ?? null],
    queryFn: ({ signal }) => api.listGalleryEntries(range, signal),
  });
  const entries = galleryQuery.data?.items ?? [];

  return (
    <div style={{ minHeight: "100vh", background: token.colorBgLayout, color: token.colorText }}>
      <PageHeader breadcrumbs={t("gallery.title")} />
      <main className="gallery-content">
        <Flex align="center" justify="space-between" wrap gap="middle" style={{ marginBottom: token.marginLG }}>
          <Flex align="center" gap="middle">
            <Typography.Title level={1} style={{ margin: 0, fontSize: token.fontSizeHeading3 }}>{t("gallery.title")}</Typography.Title>
            {galleryQuery.isSuccess && <Typography.Text type="secondary" role="status">
              {t("gallery.count", { count: entries.length })}
            </Typography.Text>}
            {galleryQuery.isFetching && !galleryQuery.isPending && <Spin size="small" aria-label={t("app.loading")} />}
          </Flex>
          <Flex align="center" gap="small" role="group" aria-labelledby="gallery-date-label">
            <Typography.Text id="gallery-date-label">{t("gallery.savedDate")}</Typography.Text>
            <DatePicker.RangePicker
              value={dateRange}
              onChange={setDateRange}
              format="YYYY-MM-DD"
              placeholder={[t("gallery.startDate"), t("gallery.endDate")]}
              allowClear
              needConfirm={false}
              style={{ width: 290 }}
            />
          </Flex>
        </Flex>

        {galleryQuery.isPending ? (
          <Flex align="center" justify="center" gap="small" role="status" style={{ minHeight: 320 }}>
            <Spin /><Typography.Text type="secondary">{t("app.loading")}</Typography.Text>
          </Flex>
        ) : galleryQuery.isError ? (
          <Alert type="error" showIcon title={t("gallery.loadFailed")}
            description={galleryQuery.error instanceof ApiError ? galleryQuery.error.detail : undefined}
            action={<Button onClick={() => void galleryQuery.refetch()} loading={galleryQuery.isFetching}>
              {t("gallery.reload")}
            </Button>} />
        ) : entries.length ? (
          <div className="gallery-grid">
            {entries.map((entry) => <GalleryCard key={entry.id} entry={entry} onPreview={() => setPreviewEntry(entry)} />)}
          </div>
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} style={{ paddingBlock: 80 }}
            description={t(range ? "gallery.dateEmpty" : "gallery.empty")} />
        )}
      </main>

      {previewEntry && <GalleryImagePreviewDialog
        ariaLabel={t("gallery.previewLabel")}
        imageUrl={api.toApiUrl(previewEntry.image.preview_url)}
        imageAlt={previewEntry.prompt || previewEntry.image.original_filename}
        title={t("gallery.prompt")}
        subtitle={previewEntry.image.original_filename}
        body={previewEntry.prompt || t("gallery.noPrompt")}
        metadataRows={metadataRows(previewEntry, locale, t).map(([label, value]) => ({ label: t(label), value }))}
        providerNotes={previewEntry.provider_notes}
        providerNotesTitle={t("gallery.providerNotes")}
        downloadUrl={previewEntry.image.download_url}
        downloadLabel={t("gallery.download")}
        closeLabel={t("gallery.closePreview")}
        onClose={() => setPreviewEntry(null)}
      />}
    </div>
  );
}
