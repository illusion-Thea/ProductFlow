import { Alert, Button, Checkbox, DatePicker, Empty, Flex, Input, Modal, Segmented, Spin, Typography, message, theme, type GetProps } from "antd";
import { ArrowLeft, ChevronLeft, ChevronRight, Folder, Grid2X2, Images, Link2, Search, Tag, Unlink2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { GalleryImagePreviewDialog } from "../components/GalleryImagePreviewDialog";
import { PageHeader } from "../components/PageHeader";
import { api, ApiError } from "../lib/api";
import { useI18n } from "../lib/preferences";
import type { GalleryEntry, GalleryFilters, UpdateGallerySkuInput } from "../lib/types";
import { GalleryCard } from "./gallery/GalleryCard";
import { GallerySkuCard } from "./gallery/GallerySkuCard";
import { GallerySkuDialog } from "./gallery/GallerySkuDialog";
import { GALLERY_BATCH_LIMIT, formatGallerySavedAt, galleryEntrySizeLabel, groupGalleryEntries, selectedGalleryEntries, type GalleryView } from "./gallery/helpers";
import "./gallery/gallery.css";

type DateRange = GetProps<typeof DatePicker.RangePicker>["value"];

function metadataRows(entry: GalleryEntry, locale: ReturnType<typeof useI18n>["locale"], t: ReturnType<typeof useI18n>["t"]) {
  return [
    ["gallery.sku", entry.sku ?? t("gallery.unassigned")],
    ["gallery.meta.size", galleryEntrySizeLabel(entry, locale)],
    ["gallery.meta.model", [entry.provider_name, entry.model_name].filter(Boolean).join(" / ") || t("common.unknown")],
    ["gallery.meta.session", entry.image_session_title],
    ["gallery.meta.candidate", entry.candidate_index != null && entry.candidate_count != null
      ? `${entry.candidate_index}/${entry.candidate_count}` : t("common.unknown")],
    ["gallery.meta.savedAtBeijing", formatGallerySavedAt(entry.created_at, locale)],
  ] as const;
}

export function GalleryPage() {
  const { token } = theme.useToken();
  const { locale, t } = useI18n();
  const queryClient = useQueryClient();
  const [messageApi, messageHolder] = message.useMessage();
  const [modal, modalHolder] = Modal.useModal();
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [dateRange, setDateRange] = useState<DateRange>(null);
  const [skuSearch, setSkuSearch] = useState("");
  const [view, setView] = useState<GalleryView>("groups");
  const [activeSku, setActiveSku] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [bindingEntries, setBindingEntries] = useState<GalleryEntry[]>([]);
  const [mutationError, setMutationError] = useState<string | null>(null);
  const [needsRefresh, setNeedsRefresh] = useState(false);
  const [refreshingSelection, setRefreshingSelection] = useState(false);
  const filters: GalleryFilters = {
    ...(dateRange?.[0] && dateRange?.[1] ? { start_date: dateRange[0].format("YYYY-MM-DD"), end_date: dateRange[1].format("YYYY-MM-DD") } : {}),
    ...(skuSearch.trim() ? { sku_query: skuSearch.trim() } : {}),
  };
  const hasFilters = Boolean(filters.start_date || filters.sku_query);
  const galleryQuery = useQuery({ queryKey: ["gallery", "entries", filters], queryFn: ({ signal }) => api.listGalleryEntries(filters, signal) });
  const skuOptionsQuery = useQuery({ queryKey: ["gallery", "sku-options"], queryFn: ({ signal }) => api.listGallerySkus(signal) });
  const entries = galleryQuery.data?.items ?? [];
  const options = skuOptionsQuery.data?.items ?? [];
  const currentSku = activeSku && skuOptionsQuery.isSuccess && !options.some(option => option.sku === activeSku) ? null : activeSku;
  const groups = groupGalleryEntries(entries);
  const unassigned = entries.filter(entry => entry.sku === null);
  const showingGroups = view === "groups" && currentSku === null;
  const visible = currentSku !== null ? entries.filter(entry => entry.sku === currentSku) : view === "unassigned" ? unassigned : entries;
  const selected = selectedGalleryEntries(visible, selectedIds);
  const allSelected = visible.length > 0 && selected.length === visible.length;
  const previewEntry = visible.find(entry => entry.id === previewId);
  const previewIndex = visible.findIndex(entry => entry.id === previewId);
  const mutation = useMutation({
    mutationFn: (input: UpdateGallerySkuInput) => api.updateGallerySku(input),
    retry: false,
    onSuccess: async result => {
      setBindingEntries([]); setSelectedIds(new Set()); setMutationError(null); setNeedsRefresh(false);
      void messageApi.success(t("gallery.saveSuccess", { count: result.items.length }));
      await queryClient.invalidateQueries({ queryKey: ["gallery"] });
    },
    onError: error => {
      setMutationError(error instanceof ApiError ? error.detail : t("gallery.saveFailed"));
      setNeedsRefresh(error instanceof ApiError && [404, 409].includes(error.status));
      void queryClient.invalidateQueries({ queryKey: ["gallery"] });
    },
  });

  useEffect(() => {
    if (!previewEntry) return;
    const handleKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLElement && (event.target.isContentEditable || ["INPUT", "TEXTAREA"].includes(event.target.tagName))) return;
      if (event.key === "ArrowRight" && previewIndex < visible.length - 1) setPreviewId(visible[previewIndex + 1].id);
      if (event.key === "ArrowLeft" && previewIndex > 0) setPreviewId(visible[previewIndex - 1].id);
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [previewEntry, previewIndex, visible]);

  function changeView(next: GalleryView) {
    setView(next); setActiveSku(null); setSelectedIds(new Set()); setPreviewId(null);
  }
  function clearFilters() { setSkuSearch(""); setDateRange(null); setSelectedIds(new Set()); }
  function openBinding(targets: GalleryEntry[]) {
    if (targets.length > GALLERY_BATCH_LIMIT) { void messageApi.warning(t("gallery.limit")); return; }
    setBindingEntries(targets); setMutationError(null); setNeedsRefresh(false); setPreviewId(null);
  }
  function toggleEntry(id: string) {
    setSelectedIds(previous => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id); else if (next.size < GALLERY_BATCH_LIMIT) next.add(id);
      return next;
    });
  }
  function selectAll() {
    if (visible.length > GALLERY_BATCH_LIMIT && !allSelected) { void messageApi.warning(t("gallery.limit")); return; }
    setSelectedIds(allSelected ? new Set() : new Set(visible.map(entry => entry.id)));
  }
  function submitSku(targets: GalleryEntry[], sku: string | null) {
    mutation.mutate({ items: targets.map(({ id, row_version }) => ({ id, row_version })), sku });
  }
  function unbind() {
    const targets = selected.filter(entry => entry.sku !== null);
    modal.confirm({ title: t("gallery.unbindTitle", { count: targets.length }), content: t("gallery.unbindHint"),
      okText: t("gallery.unbind"), cancelText: t("common.cancel"), centered: true,
      onOk: () => { submitSku(targets, null); },
    });
  }
  async function refreshBindingSelection() {
    setRefreshingSelection(true);
    try {
      const result = await api.listGalleryEntries();
      const ids = new Set(bindingEntries.map(entry => entry.id));
      const fresh = result.items.filter(entry => ids.has(entry.id));
      if (fresh.length !== ids.size) { setMutationError(t("gallery.selectionMissing")); return; }
      setBindingEntries(fresh); setNeedsRefresh(false); setMutationError(null);
      void messageApi.info(t("gallery.selectionRefreshed"));
      await queryClient.invalidateQueries({ queryKey: ["gallery"] });
    } catch (error) { setMutationError(error instanceof ApiError ? error.detail : t("gallery.saveFailed")); }
    finally { setRefreshingSelection(false); }
  }
  const title = currentSku ?? t(view === "groups" ? "gallery.sets" : view === "all" ? "gallery.allImages" : "gallery.unassigned");
  const isEmpty = showingGroups ? groups.length === 0 : visible.length === 0;
  const emptyMessage = hasFilters ? "gallery.filterEmpty" : !entries.length ? "gallery.empty"
    : showingGroups ? "gallery.noGroups" : view === "unassigned" ? "gallery.noUnassigned" : "gallery.empty";

  return <div style={{ minHeight: "100vh", background: token.colorBgLayout, color: token.colorText }}>
    {messageHolder}{modalHolder}
    <PageHeader breadcrumbs={t("gallery.title")} />
    <main className="gallery-content" style={{ paddingBottom: selected.length ? 112 : undefined }}>
      <Flex align="center" justify="space-between" wrap gap="middle" style={{ marginBottom: token.marginLG }}>
        <Flex align="center" gap="middle">
          <Typography.Title level={1} style={{ margin: 0, fontSize: token.fontSizeHeading3 }}>{t("gallery.title")}</Typography.Title>
          {galleryQuery.isSuccess && <Typography.Text type="secondary" role="status">{t("gallery.count", { count: showingGroups ? entries.length : visible.length })}</Typography.Text>}
          {galleryQuery.isFetching && !galleryQuery.isPending && <Spin size="small" aria-label={t("app.loading")} />}
        </Flex>
        <Flex align="center" wrap gap="middle" role="group" aria-label={t("gallery.title")}>
          <Flex align="center" gap="small"><label htmlFor="gallery-sku-search">{t("gallery.sku")}</label>
            <Input id="gallery-sku-search" className="gallery-sku-search" prefix={<Search size={15} />} value={skuSearch}
              placeholder={t("gallery.skuSearch")} allowClear disabled={mutation.isPending} maxLength={160}
              onChange={event => { setSkuSearch(event.target.value); setActiveSku(null); setSelectedIds(new Set()); }} /></Flex>
          <Flex align="center" gap="small" role="group" aria-labelledby="gallery-date-label">
            <Typography.Text id="gallery-date-label">{t("gallery.savedDate")}</Typography.Text>
            <DatePicker.RangePicker value={dateRange} onChange={value => { setDateRange(value); setSelectedIds(new Set()); }}
              format="YYYY-MM-DD" placeholder={[t("gallery.startDate"), t("gallery.endDate")]}
              allowClear needConfirm={false} disabled={mutation.isPending} className="gallery-date-filter" />
          </Flex>
          {hasFilters && <Button type="link" onClick={clearFilters} disabled={mutation.isPending}>{t("gallery.resetFilters")}</Button>}
        </Flex>
      </Flex>

      <Flex align="center" justify="space-between" gap="middle" wrap style={{ marginBottom: token.marginLG }}>
        <Segmented<GalleryView> value={view} onChange={changeView} disabled={mutation.isPending} aria-label={t("gallery.title")}
          options={[
            { value: "groups", label: <Flex gap={6} align="center"><Folder size={15} />{t("gallery.groups")} <Typography.Text type="secondary">{groups.length}</Typography.Text></Flex> },
            { value: "all", label: <Flex gap={6} align="center"><Grid2X2 size={15} />{t("gallery.allImages")} <Typography.Text type="secondary">{entries.length}</Typography.Text></Flex> },
            { value: "unassigned", label: <Flex gap={6} align="center"><Images size={15} />{t("gallery.unassigned")} <Typography.Text type="secondary">{unassigned.length}</Typography.Text></Flex> },
          ]} />
        <Button icon={<Tag size={15} />} onClick={() => changeView("unassigned")} disabled={!unassigned.length || mutation.isPending}>{t("gallery.organize")} {unassigned.length}</Button>
      </Flex>
      {mutationError && !bindingEntries.length && <Alert type="error" showIcon title={mutationError} closable onClose={() => setMutationError(null)} style={{ marginBottom: token.margin }} />}
      {galleryQuery.isPending ? <Flex align="center" justify="center" gap="small" role="status" style={{ minHeight: 320 }}>
        <Spin /><Typography.Text type="secondary">{t("app.loading")}</Typography.Text>
      </Flex> : galleryQuery.isError ? <Alert type="error" showIcon title={t("gallery.loadFailed")}
        description={galleryQuery.error instanceof ApiError ? galleryQuery.error.detail : undefined}
        action={<Button onClick={() => void galleryQuery.refetch()} loading={galleryQuery.isFetching}>{t("gallery.reload")}</Button>} /> : <>
        <Flex align="center" justify="space-between" gap="middle" wrap style={{ marginBottom: token.margin }}>
          <Flex align="center" gap="small">{currentSku !== null && <Button type="text" size="small" icon={<ArrowLeft size={17} />} aria-label={t("gallery.backGroups")} onClick={() => changeView("groups")} />}
            <Typography.Title level={2} style={{ margin: 0, fontSize: token.fontSizeLG, overflowWrap: "anywhere" }}>{title}</Typography.Title>
            <Typography.Text type="secondary">{t(showingGroups ? "gallery.groupCount" : "gallery.imageCount", { count: showingGroups ? groups.length : visible.length })}</Typography.Text>
          </Flex>
          <Flex align="center" gap="large">{!showingGroups && <Checkbox checked={allSelected} indeterminate={selected.length > 0 && !allSelected}
            disabled={!visible.length || mutation.isPending} onChange={selectAll}>{t("gallery.selectAll")}</Checkbox>}
            <Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{t("gallery.sortSaved")}</Typography.Text></Flex>
        </Flex>
        {currentSku !== null && <Typography.Paragraph type="secondary">{t(hasFilters ? "gallery.filteredGroupHint" : "gallery.groupHint")}</Typography.Paragraph>}
        {view === "unassigned" && visible.length > 0 && <Typography.Paragraph type="secondary">{t("gallery.unassignedHint")}</Typography.Paragraph>}
        {isEmpty ? <Flex vertical align="center" gap="middle" style={{ paddingBlock: 80 }}><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t(emptyMessage)} />
          {hasFilters ? <Button onClick={clearFilters}>{t("gallery.clearFilters")}</Button> : showingGroups && unassigned.length > 0 ? <Button onClick={() => changeView("unassigned")}>{t("gallery.bind")}</Button> : null}
        </Flex> : <div className="gallery-grid">{showingGroups
          ? groups.map(group => <GallerySkuCard key={group.sku} group={group} onOpen={() => { setActiveSku(group.sku); setSelectedIds(new Set()); }} />)
          : visible.map(entry => <GalleryCard key={entry.id} entry={entry} selected={selectedIds.has(entry.id)}
            selectionDisabled={mutation.isPending || (!selectedIds.has(entry.id) && selected.length >= GALLERY_BATCH_LIMIT)}
            onSelect={() => toggleEntry(entry.id)} onPreview={() => setPreviewId(entry.id)} />)}</div>}
        {showingGroups && unassigned.length > 0 && <Flex align="center" justify="space-between" gap="middle" wrap
          style={{ marginTop: token.marginLG, padding: token.padding, borderRadius: token.borderRadiusLG, background: token.colorBgContainer, border: `1px solid ${token.colorBorderSecondary}` }}>
          <div><Typography.Text>{t("gallery.pendingTitle", { count: unassigned.length })}</Typography.Text><div><Typography.Text type="secondary" style={{ fontSize: token.fontSizeSM }}>{t("gallery.pendingHint")}</Typography.Text></div></div>
          <Button onClick={() => changeView("unassigned")}>{t("gallery.organize")}</Button>
        </Flex>}
      </>}
      {selected.length > 0 && !bindingEntries.length && <div className="gallery-bulk-region"><Flex className="gallery-bulk-bar" align="center" gap="small" wrap role="region" aria-label={t("gallery.batchActions")}
        style={{ background: token.colorBgContainer, border: `1px solid ${token.colorBorderSecondary}`, borderRadius: token.borderRadiusLG, boxShadow: token.boxShadowSecondary }}>
        <Typography.Text role="status">{t("gallery.selected", { count: selected.length })}</Typography.Text>
        <Button type="primary" icon={<Link2 size={15} />} onClick={() => openBinding(selected)} disabled={mutation.isPending}>{t(selected.some(entry => entry.sku) ? "gallery.rebind" : "gallery.bind")}</Button>
        {selected.some(entry => entry.sku !== null) && <Button icon={<Unlink2 size={15} />} onClick={unbind} loading={mutation.isPending}>{t("gallery.unbind")}</Button>}
        <Button type="text" onClick={() => setSelectedIds(new Set())} disabled={mutation.isPending}>{t("gallery.cancelSelection")}</Button>
      </Flex></div>}
    </main>
    {bindingEntries.length > 0 && <GallerySkuDialog entries={bindingEntries} options={options} optionsFailed={skuOptionsQuery.isError}
      saving={mutation.isPending} error={mutationError} needsRefresh={needsRefresh} refreshing={refreshingSelection}
      onRefresh={() => void refreshBindingSelection()} onSave={sku => submitSku(bindingEntries, sku)} onCancel={() => { setBindingEntries([]); setMutationError(null); setNeedsRefresh(false); }} />}
    {previewEntry && <GalleryImagePreviewDialog ariaLabel={t("gallery.previewLabel")} imageUrl={api.toApiUrl(previewEntry.image.preview_url)}
      imageAlt={previewEntry.prompt || previewEntry.image.original_filename} title={t("gallery.prompt")} subtitle={previewEntry.image.original_filename}
      body={previewEntry.prompt || t("gallery.noPrompt")} metadataRows={metadataRows(previewEntry, locale, t).map(([label, value]) => ({ label: t(label), value }))}
      providerNotes={previewEntry.provider_notes} providerNotesTitle={t("gallery.providerNotes")} downloadUrl={previewEntry.image.download_url}
      downloadLabel={t("gallery.download")} closeLabel={t("gallery.closePreview")} onClose={() => setPreviewId(null)}
      extraActions={<><Button icon={<Link2 size={15} />} onClick={() => openBinding([previewEntry])}>{t(previewEntry.sku ? "gallery.rebind" : "gallery.bind")}</Button>
        <Flex align="center" justify="center" gap="middle"><Button icon={<ChevronLeft size={17} />} aria-label={t("gallery.previousImage")} disabled={previewIndex <= 0} onClick={() => setPreviewId(visible[previewIndex - 1].id)} />
          <Typography.Text type="secondary">{t("gallery.previewPosition", { index: previewIndex + 1, count: visible.length })}</Typography.Text>
          <Button icon={<ChevronRight size={17} />} aria-label={t("gallery.nextImage")} disabled={previewIndex >= visible.length - 1} onClick={() => setPreviewId(visible[previewIndex + 1].id)} /></Flex></>} />}
  </div>;
}
