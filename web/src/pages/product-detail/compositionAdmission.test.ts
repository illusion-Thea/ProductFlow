import { describe, expect, it } from "vitest";
import type { ExecutionSummary } from "../../lib/types";
import { compositionBlocked } from "./compositionAdmission";

function operation(id: string, state: ExecutionSummary["state"], previous?: string, closed = false): ExecutionSummary {
  return { operation_id: id, attempt_id: id, item_id: "item", previous_attempt_id: previous, state,
    row_version: 1, root_row_version: 1, source_kind: "prototype", source_id: "task", status_url: "/status",
    action_url: "/action", retry_url: "/retry", wait_closed_at: closed ? "2026-11-24T00:00:00Z" : null, current_recovery: null };
}

describe("composition source admission", () => {
  it("allows a completed source with only closed unknown ancestors", () => {
    const rows = [operation("A", "unknown", undefined, true), operation("B", "unknown", "A", true), operation("C", "succeeded", "B")];
    expect(compositionBlocked(rows, "C")).toBe(false);
    expect(compositionBlocked(rows, "A")).toBe(true);
    expect(compositionBlocked(rows, "B")).toBe(true);
  });
  it("blocks newer/separate unknown even when its wait has closed", () => {
    for (const closed of [false, true]) {
      expect(compositionBlocked([operation("A", "succeeded"), operation("B", "unknown", "A", closed)], "A")).toBe(true);
    }
  });
  it("blocks source-local work and another in-flight operation, but not another slot", () => {
    const source = operation("A", "succeeded");
    expect(compositionBlocked([{ ...source, state: "awaiting_local_decision" }], "A")).toBe(true);
    expect(compositionBlocked([source, operation("B", "queued", "A")], "A")).toBe(true);
    expect(compositionBlocked([source, { ...operation("B", "unknown"), item_id: "other" }], "A")).toBe(false);
    expect(compositionBlocked([], "missing")).toBe(true);
  });
  it("permits a terminal local failure only after an explicit end decision", () => {
    const source = operation("A", "failed");
    expect(compositionBlocked([source], "A")).toBe(true);
    expect(compositionBlocked([{ ...source, current_recovery: { id: "r", state: "ended", deadline_at: "", recovery_sequence: 1, last_error: null } }], "A")).toBe(false);
  });
});
