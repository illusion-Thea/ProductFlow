import { describe, expect, it } from "vitest";
import { isImageSetExports, selectedExportFiles } from "./imageSetExportContracts";
import { isImageSetWriteResponse } from "./imageSetIntent";
import type { ImageSetExports, ImageSetExportSize } from "./imageSetExportTypes";

function result(): ImageSetExports {
  const root = "root", composite = "source";
  return { image_set_id: root, composite_id: composite, source_sha256: "a".repeat(64), variants: ([800, 1200] as ImageSetExportSize[]).map((size) => {
    const id = size === 800 ? "10000000-0000-0000-0000-000000000000" : "20000000-0000-0000-0000-000000000000";
    const prefix = `/api/image-sets/${root}/composites/${composite}/exports/${id}`;
    return { spec_id: size, status: "ready", reason: null, file: { id, width: size, height: size, byte_size: 400,
      sha256: "b".repeat(64), preview_url: `${prefix}/content`, download_url: `${prefix}/download`,
      filename: `image-set-${composite}-${size}x${size}.png` } };
  }) };
}

describe("immutable image-set delivery contract", () => {
  it("binds receipts, dimensions and file URLs to the requested version", () => {
    const data = result();
    expect(isImageSetWriteResponse(data, "image_sets:root:composites:source:exports")).toBe(true);
    expect(isImageSetWriteResponse(data, "image_sets:root:composites:other:exports")).toBe(false);
    expect(isImageSetExports(data, "other", "source")).toBe(false);
    for (const patch of [{ width: 1200 }, { byte_size: 0 }, { sha256: "bad" }, { download_url: "https://elsewhere/file" }]) {
      const changed = structuredClone(data);
      Object.assign(changed.variants[0].file!, patch);
      expect(isImageSetExports(changed, "root", "source")).toBe(false);
    }
    expect(isImageSetExports({ ...data, variants: [data.variants[0], data.variants[0]] }, "root", "source")).toBe(false);
  });
  it("downloads only selected ready files and permits a single size when the other failed", () => {
    const data = result();
    expect(selectedExportFiles(data, [1200])?.map((file) => file.width)).toEqual([1200]);
    expect(selectedExportFiles(data, [800, 1200])).toHaveLength(2);
    expect(selectedExportFiles(data, [])).toBeNull();
    data.variants[1] = { spec_id: 1200, status: "failed", file: null, reason: "保存失败" };
    expect(isImageSetExports(data, "root", "source")).toBe(true);
    expect(selectedExportFiles(data, [800])).toHaveLength(1);
    expect(selectedExportFiles(data, [800, 1200])).toBeNull();
  });
});
