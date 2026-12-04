import { describe, expect, it } from "vitest";
import { COMPRESSION_CONFIRM_BYTES, formatUploadBytes, selectUploadFiles, uploadAvailability, uploadLimits, uploadNeedsCompressionConfirmation } from "./uploadSelection";

function file(name: string, type = "image/png", size = 1024) {
  return { name, type, size };
}

describe("upload selection", () => {
  it("accepts originals at and above 25 MiB without changing their bytes", () => {
    const boundary = file("boundary.png", "image/png", 25 * 1024 * 1024);
    const large = file("large.png", "image/png", 100 * 1024 * 1024);
    const valid = file("photo.webp", "image/webp");
    const result = selectUploadFiles([boundary, large, valid], { available: 3 });
    expect(result.accepted).toEqual([boundary, large, valid]);
    expect(result.accepted[1]).toBe(large);
    expect(result.rejected).toEqual([]);
  });

  it("retains an over-10 MiB original for server-side processing", () => {
    const original = file("original.jpg", "image/jpeg", 12 * 1024 * 1024);
    const result = selectUploadFiles([original], { available: 1 });
    expect(result.accepted[0]).toBe(original);
    expect(result.rejected).toEqual([]);
  });

  it("asks for compression confirmation only above 10 MiB after valid file admission", () => {
    expect(uploadNeedsCompressionConfirmation([file("boundary.png", "image/png", COMPRESSION_CONFIRM_BYTES)])).toBe(false);
    expect(uploadNeedsCompressionConfirmation([file("large.png", "image/png", COMPRESSION_CONFIRM_BYTES + 1)])).toBe(true);
    const large = selectUploadFiles([file("large.png", "image/png", 100 * 1024 * 1024)], { available: 1 });
    expect(uploadNeedsCompressionConfirmation(large.accepted)).toBe(true);
  });

  it("rechecks changed capacity before a previously chosen batch is submitted", () => {
    const files = [file("a.png", "image/png", 12 * 1024 * 1024), file("b.png")];
    expect(selectUploadFiles(files, { available: 2 }).rejected).toEqual([]);
    expect(selectUploadFiles(files, { available: 1 }).rejected).toEqual([{ name: "b.png", reason: "capacity" }]);
  });

  it("rejects empty or unsupported files without consuming valid file capacity", () => {
    const valid = file("valid.jpg", "image/jpeg");
    const result = selectUploadFiles([file("empty.png", "image/png", 0), file("fake.png", "image/svg+xml"), valid],
      { available: 1 });
    expect(result.accepted).toEqual([valid]);
    expect(result.rejected).toEqual([
      { name: "empty.png", reason: "emptyFile" },
      { name: "fake.png", reason: "invalidType" },
    ]);
  });

  it("rejects the seventh image explicitly and preserves selection order", () => {
    const files = Array.from({ length: 7 }, (_, index) => file(`${index}.png`));
    const result = selectUploadFiles(files, { available: 6 });
    expect(result.accepted).toEqual(files.slice(0, 6));
    expect(result.rejected).toEqual([{ name: "6.png", reason: "capacity" }]);
  });

  it("permits one replacement when full and does not turn extra replacement files into additions", () => {
    const replacement = file("replacement.png");
    const result = selectUploadFiles([replacement, file("extra.png")], { available: 0, replacing: true });
    expect(result.accepted).toEqual([replacement]);
    expect(result.rejected).toEqual([{ name: "extra.png", reason: "replacementCount" }]);
    expect(selectUploadFiles([file("bad.jpg", "image/jpeg", 0)], { available: 0, replacing: true }).accepted).toEqual([]);
  });

  it("honors runtime count limits without expanding the six-image ceiling", () => {
    expect(uploadLimits(4)).toEqual({ maxAssets: 4 });
    expect(uploadLimits(8)).toEqual({ maxAssets: 6 });
    expect(uploadLimits(Number.NaN)).toEqual({ maxAssets: 0 });
    expect(uploadLimits(-1)).toEqual({ maxAssets: 0 });
    expect(uploadLimits()).toEqual({ maxAssets: 6 });
  });
});

describe("upload availability", () => {
  it("reserves processing additions and blocks all further edits", () => {
    expect(uploadAvailability({ imageCount: 4, maxAssets: 6,
      request: { status: "processing", fileNames: ["a.png", "b.png"] },
    })).toEqual({ locked: true, pendingCount: 2, available: 0, canAdd: false });
  });

  it("does not allocate another slot for a replacement", () => {
    expect(uploadAvailability({ imageCount: 6, maxAssets: 6,
      request: { status: "processing", fileNames: ["a.png"], replaceId: "old-image" },
    })).toEqual({ locked: true, pendingCount: 0, available: 0, canAdd: false });
  });

  it("blocks an uncertain submission even if the caller has not also set disabled", () => {
    const state = uploadAvailability({ imageCount: 1, maxAssets: 6,
      request: { status: "unknown", fileNames: ["uncertain.png"] },
    });
    expect(state.locked).toBe(true);
    expect(state.canAdd).toBe(false);
    expect(state.pendingCount).toBe(1);
  });

  it("allows retry or new selection after a definite failure, while respecting the analysis lock", () => {
    const request = { status: "failed" as const, fileNames: ["failed.png"], error: "无效图片" };
    expect(uploadAvailability({ imageCount: 1, maxAssets: 6, request }).canAdd).toBe(true);
    expect(uploadAvailability({ imageCount: 1, maxAssets: 6, request, disabled: true }).locked).toBe(true);
    expect(uploadAvailability({ imageCount: 1, maxAssets: 6, busy: true }).canAdd).toBe(false);
  });

  it("uses binary size labels matching the confirmed byte thresholds", () => {
    expect(formatUploadBytes(25 * 1024 * 1024)).toBe("25 MiB");
    expect(formatUploadBytes(1024)).toBe("1 KiB");
    expect(formatUploadBytes(999)).toBe("999 B");
  });
});
