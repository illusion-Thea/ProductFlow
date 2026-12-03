import type { ImageSetGeneration, ImageSetGenerationStatus, ImageSetImageOperation } from "../../lib/types";

export function operationInFlight(operation: ImageSetImageOperation | null) {
  if (!operation) return false;
  return ["queued", "running", "dispatch_blocked", "awaiting_local_decision"].includes(operation.state)
    || (operation.state === "unknown" && !operation.wait_closed);
}
export function roundNeedsPolling(round?: ImageSetGenerationStatus | ImageSetGeneration) {
  return Boolean(round && (round.state === "active" || round.items.some((item) => operationInFlight(item.operation))));
}
export function mergeGenerationStatus(round: ImageSetGeneration | undefined, status: ImageSetGenerationStatus | undefined) {
  if (!round || !status || round.id !== status.id || round.status_version > status.status_version) return round;
  const operations = new Map(status.items.map((item) => [item.id, item.operation]));
  return { ...round, state: status.state, row_version: status.row_version, status_version: status.status_version,
    has_uncertain_request: status.has_uncertain_request,
    cancel_requested: status.cancel_requested, items: round.items.map((item) => ({ ...item, operation: operations.get(item.id) ?? item.operation })) };
}
export function generationArtifactsChanged(round: ImageSetGeneration | undefined, status: ImageSetGenerationStatus | undefined) {
  if (!round || !status || round.id !== status.id) return false;
  return status.items.some((item) => {
    const old = round.items.find((entry) => entry.id === item.id);
    return item.latest_composite_id !== (old?.composite?.id ?? null)
      || item.row_version !== old?.row_version
      || item.current_composite_id !== (old?.current_composite?.id ?? null) || item.selection_version !== old?.selection_version
      || item.latest_feedback_version !== (old?.composite?.feedback_version ?? 0)
      || item.current_feedback_version !== (old?.current_composite?.feedback_version ?? 0);
  }) || (round.status_version < status.status_version && !roundNeedsPolling(status));
}
export function operationLabel(operation: ImageSetImageOperation | null) {
  if (!operation) return "sets.slot.pending";
  switch (operation.state) {
    case "queued": return "sets.generation.queued";
    case "running": return "sets.generation.running";
    case "succeeded": return "sets.generation.succeeded";
    case "failed": return "sets.generation.failed";
    case "cancelled": return "sets.generation.cancelled";
    case "unknown": return operation.wait_closed ? "sets.generation.waitClosed" : "sets.generation.unknown";
    case "awaiting_local_decision": return "sets.generation.local";
    case "dispatch_blocked": return "sets.generation.blocked";
    default: return "sets.generation.loadFailed";
  }
}
