import { describe, expect, it } from "vitest";
import { isResultReview, isResultReviewStatus, reviewCategories, type ResultReview } from "./imageSetReview";
import type { ImageSetWorkflowContext } from "./imageSetWorkflowTypes";
import { appendReviewFeedback, reviewHistory } from "../pages/product-image-set/workflow/reviewFeedback";

const id = (n: number) => `${String(n).padStart(8, "0")}-1111-4111-8111-111111111111`;
const sha = "a".repeat(64);
const context = { id: id(1), set_id: id(2), environment: "b".repeat(64) } as ImageSetWorkflowContext;
const scope = { context_id: context.id, set_id: context.set_id, environment: context.environment, item_id: id(3) };
const report: ResultReview = { ...scope, id: id(5), operation_id: id(6), attempt_id: id(7), composite_sha256: sha,
  input_sha256: sha, rules_sha256: sha, rules_version: "slot_text_result_review_v2", model: "fixture-vision",
  created_at: "2026-12-11T08:00:00Z", is_mock: true, historical: false, document: { schema_version: 2, composite_id: id(4),
    items: reviewCategories.map((category) => ({ category, status: "unverifiable", location: "画面中央", evidence: "缺少可见依据", suggestion: "人工核实" })),
    file_facts: { sha256: sha, width: 800, height: 800, format: "PNG", byte_size: 128, expected_width: 1200,
      expected_height: 1200, expected_format: null, dimensions_match: false, format_match: null } } };
const valid = (value: unknown) => isResultReview(value, context, id(3), id(4), sha);

describe("version-bound image reviews", () => {
  it("accepts real file mismatch as a finding, but rejects cross-version, forged facts and partial reports", () => {
    expect(valid(report)).toBe(true);
    expect(valid({ ...report, document: { ...report.document, composite_id: id(8) } })).toBe(false);
    expect(valid({ ...report, environment: "c".repeat(64) })).toBe(false);
    expect(valid({ ...report, document: { ...report.document, items: report.document.items.slice(1) } })).toBe(false);
    expect(valid({ ...report, document: { ...report.document, file_facts: { ...report.document.file_facts, dimensions_match: true } } })).toBe(false);
    expect(valid({ ...report, document: { ...report.document, file_facts: { ...report.document.file_facts, sha256: "d".repeat(64) } } })).toBe(false);
  });
  it("keeps old immutable reports readable without fabricating file checks", () => {
    const legacy = { ...report, document: { composite_id: id(4), items: [
      { category: "text", status: "passed", evidence: "旧报告", suggestion: "" },
    ] } };
    expect(valid(legacy)).toBe(true);
    expect(valid({ ...legacy, document: { ...legacy.document, file_facts: report.document.file_facts } })).toBe(false);
  });
  it("binds lightweight status to environment, context, slot and composite", () => {
    const status = { ...scope, composite_id: id(4), status_revision: sha, operation: null,
      admission: { can_submit: false, requires_acknowledgement: true }, provider_error: null, model: "fixture",
      reference_available: true, artifact_revision: 2, latest_review_id: report.id };
    expect(isResultReviewStatus(status, context, id(3), id(4))).toBe(true);
    expect(isResultReviewStatus({ ...status, composite_id: id(8) }, context, id(3), id(4))).toBe(false);
    expect(isResultReviewStatus({ ...status, item_id: id(8) }, context, id(3), id(4))).toBe(false);
  });
  it("adds only explicitly selected problems to feedback, retains typing and avoids duplicate append", () => {
    const original = "保留原有输入，不修改商品颜色";
    const output = appendReviewFeedback(original, report, [1, 3, 99], 2);
    expect(output.startsWith(original)).toBe(true);
    expect(output).toContain("成图 V2");
    expect(output).toContain("【关键结构】");
    expect(output).toContain("【文字】");
    expect(output).not.toContain("【构图排版】");
    expect(appendReviewFeedback(output, report, [1, 3], 2)).toBe(output);
    expect(appendReviewFeedback(original, report, [], 2)).toBe(original);
    const passed = { ...report, document: { ...report.document, items: report.document.items.map((i) => ({ ...i, status: "pass" as const })) } };
    expect(appendReviewFeedback(original, passed, [0, 1], 2)).toBe(original);
  });
});

it("keeps the checked report across a page shift, without duplicating it or leaking into another composite", () => {
  const rows = Array.from({ length: 21 }, (_, index) => ({ ...report, id: id(index + 20) }));
  const selected = rows[20];
  const first = rows.slice(0, 20);
  const viewed = { id: report.document.composite_id, sha256: report.composite_sha256 };
  expect(reviewHistory(first, viewed).report).toBe(first[0]);
  const overlap = [...first, { ...first[19] }, selected];
  expect(reviewHistory(overlap, viewed).options).toEqual(rows);
  expect(reviewHistory(overlap, viewed, first[19]).report).toBe(first[19]);
  expect(reviewHistory(overlap, viewed, selected).options).toEqual(rows);
  expect(overlap).toHaveLength(22);
  const shifted = reviewHistory(first, viewed, selected);
  expect(shifted.report).toBe(selected);
  expect(shifted.options).toEqual(rows);
  expect(appendReviewFeedback("手写", shifted.report!, [0, 1], 1)).toContain(selected.id);
  const updated = { ...selected, historical: true };
  const next = reviewHistory([...first, updated], viewed, selected);
  expect(next.report).toBe(updated);
  expect(next.options).toHaveLength(21);
  expect(reviewHistory([], { ...viewed, id: id(99) }, selected).report).toBeUndefined();
  expect(reviewHistory([], { ...viewed, sha256: "b".repeat(64) }, selected).options).toEqual([]);
});
