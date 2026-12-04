import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { EXPORT_SIZES, selectedExportFiles } from "../../lib/imageSetExportContracts";
import type { ImageSetExports, ImageSetExportSize } from "../../lib/imageSetExportTypes";
import type { ImageSetComposite } from "../../lib/types";
import { useI18n } from "../../lib/preferences";
import type { useImageSet } from "./useImageSet";

interface Preferences { selected: ImageSetExportSize[]; preview: "original" | ImageSetExportSize; tab: "copy" | "export" }
const defaults: Preferences = { selected: [800], preview: "original", tab: "copy" };

async function saveDownload(path: string, filename: string) {
  const blob = await api.downloadImageSetFile(path);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = filename;
  document.body.appendChild(link); link.click(); link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function useImageSetExports(state: ReturnType<typeof useImageSet>, composite?: ImageSetComposite | null) {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const rootId = state.id;
  const id = composite?.id ?? "";
  const key = ["image-set-exports", rootId, id];
  const [preferences, setPreferences] = useState<Record<string, Preferences>>({});
  const [notices, setNotices] = useState<Record<string, { error?: string; success?: string }>>({});
  const [working, setWorking] = useState<{ id: string; sizes: readonly ImageSetExportSize[] } | null>(null);
  const [downloading, setDownloading] = useState(false);
  const query = useQuery({ queryKey: key, enabled: Boolean(rootId && composite), retry: false,
    queryFn: () => api.getImageSetExports(rootId!, id) });
  const pref = preferences[id] ?? defaults;
  const patch = (value: Partial<Preferences>, target = id) => setPreferences((current) => ({
    ...current, [target]: { ...(current[target] ?? defaults), ...value },
  }));
  const unavailable = (size: ImageSetExportSize) => !composite ? t("sets.export.loadFailed")
    : composite.width !== composite.height ? t("sets.export.nonSquare")
    : composite.width < size ? t("sets.export.tooSmall", { size }) : null;
  const options = EXPORT_SIZES.map((size) => query.data?.variants.find((entry) => entry.spec_id === size)
    ?? { spec_id: size, status: unavailable(size) ? "unavailable" as const : "not_prepared" as const,
      reason: unavailable(size), file: null });
  const selected = pref.selected.filter((size) => options.find((entry) => entry.spec_id === size)?.status !== "unavailable");
  const previewFile = pref.preview === "original" ? null : options.find((entry) => entry.spec_id === pref.preview)?.file;
  const busy = state.busy || state.pending || downloading || Boolean(working);

  function run(sizes: ImageSetExportSize[], action: "preview" | "download" | "prepare") {
    if (busy || !rootId || !composite || !sizes.length || sizes.some((size) => unavailable(size))) return;
    const source = composite;
    state.planActions.perform(async () => {
      setWorking({ id: source.id, sizes }); setNotices((current) => ({ ...current, [source.id]: {} }));
      try {
        let result: ImageSetExports | undefined = query.data;
        if (!result || !selectedExportFiles(result, sizes)) {
          result = await api.prepareImageSetExports(rootId, source.id, sizes);
          queryClient.setQueryData(key, result);
        }
        if (result.source_sha256 !== source.sha256) throw new Error(t("sets.export.loadFailed"));
        const files = selectedExportFiles(result, sizes);
        if (!files) throw new Error(t("sets.export.prepareFailed"));
        if (action === "preview") patch({ preview: sizes[0] }, source.id);
        if (action === "download") {
          const zip = `/api/image-sets/${rootId}/composites/${source.id}/exports/download.zip?${files.map((file) => `variant_id=${encodeURIComponent(file.id)}`).join("&")}`;
          await saveDownload(files.length === 1 ? files[0].download_url : zip,
            files.length === 1 ? files[0].filename : `image-set-${source.id}-800-1200.zip`);
          setNotices((current) => ({ ...current, [source.id]: { success: t("sets.export.downloaded") } }));
        }
      } catch (error) {
        void queryClient.invalidateQueries({ queryKey: key });
        setNotices((current) => ({ ...current, [source.id]: { error: error instanceof Error ? error.message : t("sets.export.downloadFailed") } }));
        throw error; // Shared receipt recovery remains available for ambiguous preparation responses.
      } finally { setWorking(null); }
    });
  }
  async function downloadOriginal() {
    if (!composite || downloading) return;
    const source = composite;
    setDownloading(true); setNotices((current) => ({ ...current, [source.id]: {} }));
    try {
      await saveDownload(source.download_url, `image-set-${source.id}-original.png`);
      setNotices((current) => ({ ...current, [source.id]: { success: t("sets.export.downloaded") } }));
    } catch (error) {
      setNotices((current) => ({ ...current, [source.id]: { error: error instanceof Error ? error.message : t("sets.export.downloadFailed") } }));
    } finally { setDownloading(false); }
  }
  return {
    options, selected, tab: pref.tab, busy, query, notice: notices[id], downloading,
    preparing: working?.id === id ? working.sizes : [],
    preview: previewFile ? pref.preview : "original", previewFile,
    select: (size: ImageSetExportSize, checked: boolean) => patch({ selected: checked
      ? EXPORT_SIZES.filter((value) => value === size || selected.includes(value)) : selected.filter((value) => value !== size) }),
    setTab: (tab: "copy" | "export") => patch({ tab }),
    openFor: (target: string) => patch({ tab: "export" }, target),
    showPreview: (size: "original" | ImageSetExportSize) => size === "original" ? patch({ preview: size }) : run([size], "preview"),
    retry: (size: ImageSetExportSize) => run([size], "prepare"),
    download: () => run(selected, "download"), downloadOriginal,
  };
}
