import type { ResultReview, ReviewCategory } from "../../../lib/imageSetReview";
import { workflowT as w } from "./messages";

export const reviewCategoryKeys = {
  product_consistency: "reviewProduct", structure: "reviewStructure", anatomy_clothing: "reviewAnatomy",
  text: "reviewText", layout: "reviewLayout", specification: "reviewSpecification",
} as const satisfies Record<ReviewCategory, Parameters<typeof w>[0]>;

export function reviewHistory(rows: ResultReview[], viewed: { id: string; sha256: string }, selected?: ResultReview) {
  const byId = new Map<string, ResultReview>();
  for (const row of rows) if (!byId.has(row.id)) byId.set(row.id, row);
  const options = [...byId.values()];
  if (!selected || selected.document.composite_id !== viewed.id || selected.composite_sha256 !== viewed.sha256)
    return { options, report: options[0] };
  const current = byId.get(selected.id);
  if (!current) options.push(selected);
  return { options, report: current ?? selected };
}

export function appendReviewFeedback(current: string, report: ResultReview, indices: number[], version: number): string {
  const chosen = new Set(indices);
  const lines = report.document.items.flatMap((item, index) => chosen.has(index) && ["issue", "unverifiable"].includes(item.status)
    ? [w("reviewFeedbackItem", { category: w(reviewCategoryKeys[item.category]), location: item.location || w("reviewWholeImage"),
      evidence: item.evidence, suggestion: item.suggestion || w("reviewManualCheck") })] : []);
  if (!lines.length) return current;
  const block = `${w("reviewFeedbackHeader", { version, report: report.id })}\n${lines.join("\n")}`;
  return current.includes(block) ? current : [current, block].filter(Boolean).join("\n\n");
}
