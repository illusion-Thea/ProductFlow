import type { ResultReview, ReviewCategory } from "../../../lib/imageSetReview";
import { workflowT as w } from "./messages";

export const reviewCategoryKeys = {
  product_consistency: "reviewProduct", structure: "reviewStructure", anatomy_clothing: "reviewAnatomy",
  text: "reviewText", layout: "reviewLayout", specification: "reviewSpecification",
} as const satisfies Record<ReviewCategory, Parameters<typeof w>[0]>;

export function appendReviewFeedback(current: string, report: ResultReview, indices: number[], version: number): string {
  const chosen = new Set(indices);
  const lines = report.document.items.flatMap((item, index) => chosen.has(index) && ["issue", "unverifiable"].includes(item.status)
    ? [w("reviewFeedbackItem", { category: w(reviewCategoryKeys[item.category]), location: item.location || w("reviewWholeImage"),
      evidence: item.evidence, suggestion: item.suggestion || w("reviewManualCheck") })] : []);
  if (!lines.length) return current;
  const block = `${w("reviewFeedbackHeader", { version, report: report.id })}\n${lines.join("\n")}`;
  return current.includes(block) ? current : [current, block].filter(Boolean).join("\n\n");
}
