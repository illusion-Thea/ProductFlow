import type { ImageSetReferenceAsset } from "../../../lib/imageSetWorkflowTypes";
import type { ImageSetIntentScope } from "../../../lib/imageSetIntentScope";
import { isWorkflowReference } from "../../../lib/imageSetWorkflowContracts";
import { imageSetIntentsChanged } from "../../../lib/imageSetIntent";

function key(environment: string, scope: ImageSetIntentScope) {
  return `productflow.workflow.upload:${environment}:${scope.rootId}:${scope.contextId}:${scope.itemId}`;
}
export function retainWorkflowUpload(reference: ImageSetReferenceAsset, scope?: ImageSetIntentScope) {
  if (!scope?.contextId || !scope.itemId) return;
  sessionStorage.setItem(key(reference.environment, scope), JSON.stringify(reference));
  window.dispatchEvent(new Event(imageSetIntentsChanged));
}
export function readWorkflowUpload(environment: string, scope: ImageSetIntentScope) {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key(environment, scope)) ?? "null");
    return isWorkflowReference(value, scope.rootId, environment) ? value : null;
  } catch { return null; }
}
export function clearWorkflowUpload(environment: string, scope: ImageSetIntentScope, referenceId: string | null) {
  if (referenceId && readWorkflowUpload(environment, scope)?.id === referenceId) sessionStorage.removeItem(key(environment, scope));
}
