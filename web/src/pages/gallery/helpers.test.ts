import { describe, expect, it } from "vitest";

import type { GalleryEntry } from "../../lib/types";
import { formatGallerySavedAt, galleryEntrySizeLabel, groupGalleryEntries, selectedGalleryEntries } from "./helpers";

const createdAt = "2026-04-28T00:00:00Z";

function entry(overrides: Partial<GalleryEntry>): GalleryEntry {
  return {
    id: "gallery-1",
    sku: null,
    row_version: 1,
    image_session_asset_id: "asset-1",
    image_session_round_id: "round-1",
    image_session_id: "session-1",
    image_session_title: "session",
    image: {
      id: "asset-1",
      kind: "generated_image",
      original_filename: "asset.png",
      mime_type: "image/png",
      download_url: "/download",
      preview_url: "/preview",
      thumbnail_url: "/thumb",
      created_at: createdAt,
    },
    prompt: "prompt",
    size: "2048x2048",
    actual_size: "1024x1024",
    model_name: "mock",
    provider_name: "mock",
    prompt_version: "v1",
    provider_response_id: null,
    image_generation_call_id: null,
    generation_group_id: null,
    candidate_index: 1,
    candidate_count: 1,
    base_asset_id: null,
    selected_reference_asset_ids: [],
    provider_notes: [],
    created_at: createdAt,
    ...overrides,
  };
}

describe("gallery helpers", () => {
  it("groups exact SKU labels and keeps saved-time order without including unclassified images", () => {
    const entries = [entry({ id: "latest", sku: "001-a" }), entry({ id: "unclassified" }),
      entry({ id: "other", sku: "001-A" }), entry({ id: "earlier", sku: "001-a" })];
    const groups = groupGalleryEntries(entries);
    expect(groups.map(group => [group.sku, group.entries.map(item => item.id)]))
      .toEqual([["001-a", ["latest", "earlier"]], ["001-A", ["other"]]]);
    expect(entries.map(item => item.id)).toEqual(["latest", "unclassified", "other", "earlier"]);
    expect(groupGalleryEntries([entry({})])).toEqual([]);
  });

  it("limits an explicit selection to visible results even after entries move or disappear", () => {
    expect(selectedGalleryEntries([entry({ id: "visible" }), entry({ id: "unselected" })],
      new Set(["visible", "filtered-out", "deleted"])).map(item => item.id)).toEqual(["visible"]);
  });

  it("formats requested and actual size metadata", () => {
    expect(galleryEntrySizeLabel(entry({}))).toBe("实际 1024x1024 · 请求 2048x2048");
    expect(galleryEntrySizeLabel(entry({}), "en-US")).toBe("Actual 1024x1024 · Requested 2048x2048");
    expect(galleryEntrySizeLabel(entry({ size: "1024x1024", actual_size: "1024x1024" }))).toBe("1024x1024");
    expect(galleryEntrySizeLabel(entry({ size: null, actual_size: null }))).toBe("尺寸未知");
    expect(galleryEntrySizeLabel(entry({ size: null, actual_size: null }), "en-US")).toBe("Unknown size");
  });

  it("displays saved time in Beijing regardless of UTC boundary and legacy timezone omission", () => {
    expect(formatGallerySavedAt("2026-11-30T16:00:00Z")).toBe("2026/12/01 00:00");
    expect(formatGallerySavedAt("2026-11-30T16:00:00")).toBe("2026/12/01 00:00");
    expect(formatGallerySavedAt("2026-12-01T00:00:00+08:00")).toBe("2026/12/01 00:00");
    expect(formatGallerySavedAt("2026-12-02T15:59:59.999999Z")).toBe("2026/12/02 23:59");
    expect(formatGallerySavedAt("invalid")).toBe("--");
  });
});
