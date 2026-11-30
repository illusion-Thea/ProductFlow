import type { ExecutionSummary } from "../../lib/types";

const activeStates = new Set(["queued", "running", "unknown", "awaiting_local_decision", "dispatch_blocked"]);

// Match server admission for the selected base. An unknown source is never exempt.
export function compositionBlocked(operations: ExecutionSummary[], attemptId: string | undefined): boolean {
  const source = operations.find((row) => row.attempt_id === attemptId);
  if (!source || !(source.state === "succeeded" || (source.state === "failed" && source.current_recovery?.state === "ended"))) return true;
  const ancestors = new Set<string>();
  let previous = source.previous_attempt_id;
  while (previous && !ancestors.has(previous)) {
    ancestors.add(previous);
    previous = operations.find((row) => row.attempt_id === previous)?.previous_attempt_id;
  }
  return operations.some((row) => row.item_id === source.item_id && row.operation_id !== source.operation_id && activeStates.has(row.state)
    && !(row.state === "unknown" && row.wait_closed_at && ancestors.has(row.attempt_id)));
}
