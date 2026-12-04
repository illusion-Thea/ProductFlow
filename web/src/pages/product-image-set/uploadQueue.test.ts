import { describe, expect, it } from "vitest";
import { ApiError } from "../../lib/api";
import type { ImageSetDetail } from "../../lib/types";
import { createDraft } from "./model";
import { resolveRetainedUpload, retainOtherUploads, uploadOneByOne, type RetainedUpload } from "./uploadQueue";

const file = (name: string) => new File([name], name, { type: "image/png" });
const record = (row_version = 1): ImageSetDetail => ({
  id: "set", title: null, product_name: "", row_version, draft_revision: 1, assets: [], draft: createDraft(),
  active_analysis_operation_id: null, active_planning_operation_id: null, latest_analysis_id: null, latest_analysis: null,
  created_at: "2026-12-02T00:00:00Z", updated_at: "2026-12-02T00:00:00Z",
});
const describeError = (error: unknown) => error instanceof Error ? error.message : "上传失败";

describe("individual image-set uploads", () => {
  it("keeps unselected failed files when one selected retry succeeds or becomes unknown", () => {
    const untouched = file("untouched.png"), selected = file("selected.png");
    const others: RetainedUpload = { files: [untouched], issues: [{ file: untouched, message: "原失败原因" }] };
    expect(retainOtherUploads(null, others)).toEqual(others);
    const merged = retainOtherUploads({ files: [selected], uncertainFile: selected, issues: [] }, others);
    expect(merged?.files).toEqual([untouched, selected]);
    expect(resolveRetainedUpload(merged, true)).toEqual(others);
  });
  it("keeps successes before and after a corrupt or server-rejected image and advances the version", async () => {
    const files = [file("first.png"), file("corrupt.png"), file("rejected.png"), file("last.png")];
    const submitted: [string, number][] = [], saved: number[] = [];
    let remaining: RetainedUpload | null = null;
    await expect(uploadOneByOne(record(), { files, issues: [] }, {
      validate: async (current) => { if (current === files[1]) throw new Error("解码失败"); },
      submit: async (current, next) => {
        submitted.push([next.name, current.row_version]);
        if (next === files[2]) throw new ApiError(400, "图片格式无效");
        return record(current.row_version + 1);
      },
      isUncertain: () => false, describeError,
      onRecord: (current) => saved.push(current.row_version), onRemaining: (next) => { remaining = next; },
    })).rejects.toThrow("corrupt.png：解码失败");
    expect(submitted).toEqual([["first.png", 1], ["rejected.png", 2], ["last.png", 2]]);
    expect(saved).toEqual([2, 3]);
    expect(remaining).toMatchObject({ files: [files[1], files[2]], issues: [
      { file: files[1], message: "corrupt.png：解码失败" }, { file: files[2], message: "rejected.png：图片格式无效" },
    ] });
  });

  it("pauses at an unknown request and resolves only that file, retaining earlier failures and untouched files", async () => {
    const files = [file("bad.png"), file("unknown.png"), file("waiting.png")];
    const submitted: File[] = [];
    let remaining: RetainedUpload | null = null;
    await expect(uploadOneByOne(record(), { files, issues: [] }, {
      validate: async (current) => { if (current === files[0]) throw new Error("解码失败"); },
      submit: async (_current, next) => { submitted.push(next); throw new TypeError("lost response"); },
      isUncertain: () => submitted.length > 0, describeError, onRecord: () => {},
      onRemaining: (next) => { remaining = next; },
    })).rejects.toThrow("lost response");
    expect(submitted).toEqual([files[1]]);
    expect(remaining).toMatchObject({ files, uncertainFile: files[1] });
    expect(resolveRetainedUpload(remaining, true)).toMatchObject({ files: [files[0], files[2]],
      issues: [{ file: files[0], message: "bad.png：解码失败" }] });
    const closed = resolveRetainedUpload(remaining, false);
    expect(closed?.files).toEqual(files);
    expect(closed?.uncertainFile).toBeUndefined();
    expect(resolveRetainedUpload({ files: [files[1]], uncertainFile: files[1], issues: [] }, true)).toBeNull();
  });

  it.each([new ApiError(409, "版本冲突"), new ApiError(401, "需要登录"), new TypeError("context unavailable")])(
    "stops before later files when upload admission fails: %s", async (failure) => {
      const files = [file("first.png"), file("waiting.png")];
      let calls = 0, remaining: RetainedUpload | null = null;
      await expect(uploadOneByOne(record(), { files, issues: [] }, {
        validate: async () => {}, submit: async () => { calls += 1; throw failure; },
        isUncertain: () => false, describeError, onRecord: () => {}, onRemaining: (next) => { remaining = next; },
      })).rejects.toBe(failure);
      expect(calls).toBe(1);
      expect(remaining).toMatchObject({ files });
    },
  );
});
