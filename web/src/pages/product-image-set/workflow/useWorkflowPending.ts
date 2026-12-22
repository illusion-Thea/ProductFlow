import { createContext, useContext, useEffect, useLayoutEffect, useState } from "react";
import { workflowT } from "./messages";
import { api } from "../../../lib/api";
import { imageSetIntentsChanged, type ImageSetIntent } from "../../../lib/imageSetIntent";
import { imageSetScopesConflict, workflowReceiptOwner, type ImageSetIntentScope } from "../../../lib/imageSetIntentScope";

// Only the mounted handler for this exact key can replace the page-level fallback.
export const WorkflowReceiptContext = createContext<{
  key?: string; show: (key?: string) => void;
} | null>(null);

function retained() {
  try { return { rows: api.pendingImageSetWrites(), error: "" }; }
  catch { return { rows: [] as ImageSetIntent[], error: workflowT("receiptUnavailable") }; }
}

export function useWorkflowPending(environment: string, scope: ImageSetIntentScope,
  owner: ReturnType<typeof workflowReceiptOwner> = scope.group) {
  const [saved, setSaved] = useState(retained);
  useEffect(() => {
    const refresh = () => setSaved(retained());
    window.addEventListener(imageSetIntentsChanged, refresh);
    window.addEventListener("storage", refresh);
    refresh();
    return () => { window.removeEventListener(imageSetIntentsChanged, refresh); window.removeEventListener("storage", refresh); };
  }, []);
  const conflicts = saved.rows.filter((row) => row.environment === environment
    && (!row.scope || imageSetScopesConflict(row.scope, scope)));
  const rows = conflicts.filter((row) => workflowReceiptOwner(row.route, row.scope) === owner
    && row.scope?.contextId === scope.contextId && row.scope?.itemId === scope.itemId);
  const fallback = useContext(WorkflowReceiptContext);
  const show = fallback?.show;
  const key = rows.find((row) => row.key === fallback?.key)?.key;
  useLayoutEffect(() => {
    if (!key || !show) return;
    show(key);
    return () => show(undefined);
  }, [key, show]);
  return { rows, error: saved.error, blocked: Boolean(saved.error || conflicts.length) };
}
