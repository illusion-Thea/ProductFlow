import { describe, expect, it } from "vitest";
import { addDemoVersion, buildPlans, createDraft, linkedDimension, normalizeDraft, totalCount, updateFeedback,
  validCounts, validImage, validSize, type Plan, type ResultItem } from "./model";

describe("image-set configuration", () => {
  it("keeps arbitrary text and supplement intact, including explicit empty text", () => {
    const draft = { ...createDraft(), product_info_text: "[拍摄禁忌]\n不要强塑形\n无标题 🌿",
      user_supplementary_input: "莫代尔棉", info: { name: "不应恢复的旧内容" } };
    const normalized = normalizeDraft(draft);
    expect(normalized.product_info_text).toBe(draft.product_info_text);
    expect(normalized.user_supplementary_input).toBe("莫代尔棉");
    expect(normalized.info).toBeUndefined();
    expect(normalizeDraft({ ...draft, product_info_text: "" }).product_info_text).toBe("");
  });
  it("recovers old unsaved backups without rendering a seven-field form", () => {
    const old = JSON.parse(JSON.stringify(createDraft()));
    delete old.product_info_text; delete old.user_supplementary_input;
    old.info = { name: "旧商品", audience: "", styling: "日常" };
    expect(normalizeDraft(old).product_info_text).toBe("[产品名称]\n旧商品\n\n[场景适配与穿搭方案]\n日常");
    expect(normalizeDraft(old).user_supplementary_input).toBe("");
  });
  it("counts only enabled groups and retains their configuration when toggled", () => {
    const draft = createDraft();
    expect(totalCount(draft)).toBe(10);
    draft.groups.detail = false;
    expect(totalCount(draft)).toBe(6);
    expect(draft.types.detail.count).toBe(4);
    draft.types.selling.count += 4;
    expect(validCounts(draft)).toBe(true);
    draft.groups.detail = true;
    expect(validCounts(draft)).toBe(false);
  });
  it("supports one selected image and an empty selection without inventing slots", () => {
    const draft = createDraft();
    draft.groups.main = false; draft.types.detail.count = 1;
    expect(buildPlans(draft, {})).toHaveLength(1);
    draft.groups.detail = false;
    expect(buildPlans(draft, {})).toEqual([]);
    expect(totalCount(draft)).toBe(0);
  });
  it("restores plan edits after reducing counts, without assigning them to a different type", () => {
    const draft = createDraft();
    const saved: Record<string, Plan> = {
      "selling-3": { id: "selling-3", kind: "selling", number: 3, purpose: "独立场景", prompt: "保留已确认商品特征", copy: "人工修订文案" },
    };
    draft.types.selling.count = 1;
    expect(buildPlans(draft, saved).find((plan) => plan.id === "selling-3")).toBeUndefined();
    draft.types.selling.count = 3;
    expect(buildPlans(draft, saved).find((plan) => plan.id === "selling-3")?.copy).toBe("人工修订文案");
    expect(buildPlans(draft, saved).find((plan) => plan.id === "scene-1")?.copy).toBe("");
  });
  it.each([0, -1, 1.5, 11, Number.NaN])("rejects an invalid count %s", (count) => {
    const draft = createDraft(); draft.types.selling.count = count;
    expect(validCounts(draft)).toBe(false);
  });
});

describe("image-set dimensions", () => {
  it.each([["2048", "2048"], ["2048", "3072"], ["1536", "2048"], ["3072", "2048"], ["512", "3840"]])("accepts exact pixels %s × %s", (w, h) => {
    expect(validSize(w, h)).toBe(true);
  });
  it.each([["", "2048"], ["2048.5", "2048"], ["511", "2048"], ["2049", "2048"], ["4096", "2048"], ["2e3", "2048"]])("rejects rather than calibrates %s × %s", (w, h) => {
    expect(validSize(w, h)).toBe(false);
  });
  it("links both directions and leaves validation to the user for non-aligned results", () => {
    expect(linkedDimension("1024", 3, 2)).toBe("1536");
    expect(linkedDimension("1536", 2, 3)).toBe("1024");
    expect(linkedDimension("1000", 3, 2)).toBe("1500");
    expect(validSize("1000", "1500")).toBe(false);
    expect(linkedDimension("", 3, 2)).toBe("");
  });
});

describe("image-set local files", () => {
  it("accepts large originals for backend compression and rejects unsupported or empty files", () => {
    expect(validImage({ type: "image/png", size: 25 * 1024 * 1024 })).toBe(true);
    expect(validImage({ type: "image/png", size: 25 * 1024 * 1024 + 1 })).toBe(true);
    expect(validImage({ type: "image/jpeg", size: 100 * 1024 * 1024 })).toBe(true);
    expect(validImage({ type: "image/png", size: Number.NaN })).toBe(false);
    expect(validImage({ type: "image/png", size: Number.POSITIVE_INFINITY })).toBe(false);
    expect(validImage({ type: "image/png", size: 0 })).toBe(false);
    expect(validImage({ type: "image/svg+xml", size: 120 })).toBe(false);
  });
});

describe("explicit example-version actions", () => {
  const result: ResultItem = { id: "example", kind: "selling", number: 1, status: "ready", width: 2048, height: 2048, selected: 1,
    versions: [{ id: 1, image: "example", prompt: "原图约束", copy: "旧文案", feedback: "undecided" }] };
  it("feedback affects only the selected version and does not mutate prior state", () => {
    const adopted = updateFeedback(result, "adopted");
    const revised = addDemoVersion(adopted, "原图约束", "新文案");
    expect(revised.versions).toHaveLength(2);
    expect(revised.versions[0]).toMatchObject({ copy: "旧文案", feedback: "adopted" });
    expect(revised.versions[1]).toMatchObject({ copy: "新文案", feedback: "undecided" });
    expect(result.versions[0].feedback).toBe("undecided");
    expect(updateFeedback(revised, "discarded").versions[0].feedback).toBe("adopted");
  });
  it("unchanged edits do not create a new version; viewing an older one does not overwrite later versions", () => {
    expect(addDemoVersion(result, "原图约束", "旧文案")).toBe(result);
    const revised = addDemoVersion(result, "原图约束", "第二版");
    const fromOriginal = addDemoVersion({ ...revised, selected: 1 }, "修改构图", "第三版");
    expect(fromOriginal.selected).toBe(3);
    expect(fromOriginal.versions[1].copy).toBe("第二版");
  });
});
