import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("gallery date queries", () => {
  it("combines dates with a trimmed, URL-encoded literal SKU query", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] })));
    vi.stubGlobal("fetch", fetchMock);
    await api.listGalleryEntries({ start_date: "2026-12-01", end_date: "2026-12-03", sku_query: "  00A_%/+  " });
    expect(fetchMock).toHaveBeenCalledWith("/api/gallery?start_date=2026-12-01&end_date=2026-12-03&sku_query=00A_%25%2F%2B",
      expect.objectContaining({ credentials: "include" }));
  });

  it("uses the unfiltered SKU directory and sends versioned changes with cookies", async () => {
    const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({ items: [] }))));
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    await api.listGallerySkus(controller.signal);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/gallery/skus",
      expect.objectContaining({ credentials: "include", signal: controller.signal }));
    const payload = { items: [{ id: "entry-1", row_version: 2 }], sku: null };
    await api.updateGallerySku(payload);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/gallery/sku",
      expect.objectContaining({ method: "PATCH", credentials: "include", body: JSON.stringify(payload) }));
  });

  it("keeps a batch conflict actionable without automatically retrying the write", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "请刷新选中图片后重试" }), { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(api.updateGallerySku({ items: [{ id: "entry-1", row_version: 1 }], sku: "001" }))
      .rejects.toMatchObject({ status: 409, detail: "请刷新选中图片后重试" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("sends calendar dates unchanged with cookies and cancellation", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] })));
    vi.stubGlobal("fetch", fetchMock);
    const controller = new AbortController();
    await api.listGalleryEntries({ start_date: "2026-11-30", end_date: "2026-12-02" }, controller.signal);
    expect(fetchMock).toHaveBeenCalledWith("/api/gallery?start_date=2026-11-30&end_date=2026-12-02",
      expect.objectContaining({ credentials: "include", signal: controller.signal }));
  });

  it("omits date parameters when the range is cleared", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] })));
    vi.stubGlobal("fetch", fetchMock);
    expect(await api.listGalleryEntries({ sku_query: "  " })).toEqual({ items: [] });
    expect(fetchMock).toHaveBeenCalledWith("/api/gallery", expect.objectContaining({ credentials: "include" }));
  });

  it("retains the server's actionable validation message", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ detail: "保存日期的开始日期不能晚于结束日期" }), { status: 400 },
    )));
    await expect(api.listGalleryEntries({ start_date: "2026-12-02", end_date: "2026-12-01" }))
      .rejects.toMatchObject({ status: 400, detail: "保存日期的开始日期不能晚于结束日期" });
  });
});
