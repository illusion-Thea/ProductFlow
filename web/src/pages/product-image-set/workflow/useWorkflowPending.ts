import { useEffect, useState } from "react";
import { api } from "../../../lib/api";
import { imageSetIntentsChanged, type ImageSetIntent } from "../../../lib/imageSetIntent";
import { imageSetScopesConflict, type ImageSetIntentScope } from "../../../lib/imageSetIntentScope";

function retained() {
  try { return { rows: api.pendingImageSetWrites(), error: "" }; }
  catch (error) { return { rows: [] as ImageSetIntent[], error: error instanceof Error ? error.message : "提交记录不可用。" }; }
}

export function useWorkflowPending(environment: string, scope: ImageSetIntentScope) {
  const [saved, setSaved] = useState(retained);
  useEffect(() => {
    const refresh = () => setSaved(retained());
    window.addEventListener(imageSetIntentsChanged, refresh);
    window.addEventListener("storage", refresh);
    refresh();
    return () => { window.removeEventListener(imageSetIntentsChanged, refresh); window.removeEventListener("storage", refresh); };
  }, []);
  const rows = saved.rows.filter((row) => row.environment === environment
    && (!row.scope || imageSetScopesConflict(row.scope, scope)));
  return { rows, error: saved.error, blocked: Boolean(saved.error || rows.length) };
}
