import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("gallery date queries", () => {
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
    expect(await api.listGalleryEntries()).toEqual({ items: [] });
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
