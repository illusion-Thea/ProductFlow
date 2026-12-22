export interface ImageSetIntentScope {
  rootId: string;
  contextId?: string;
  itemId?: string;
  group: "shared" | "preparation" | "image" | "review";
  resourceId?: string;
}

export function imageSetIntentScope(route: string, hint?: ImageSetIntentScope): ImageSetIntentScope {
  const parts = route.split(":");
  const rootId = parts[1] ?? "create";
  if (hint && hint.rootId !== rootId) throw new Error("提交范围不匹配，请保留草稿并刷新。");
  if (parts[2] === "workflow" && parts.length === 6) {
    const result: ImageSetIntentScope = { rootId, contextId: parts[3], itemId: parts[4],
      group: parts[5] === "generate" ? hint?.group === "image" ? "image" : "shared" : "preparation" };
    if (hint && (hint.contextId !== result.contextId || hint.itemId !== result.itemId)) {
      throw new Error("提交槽位不匹配，请保留草稿并刷新。");
    }
    return result;
  }
  return hint ?? { rootId, group: "shared" };
}

// Mutually exclusive writes can have different recovery handlers.
export function workflowReceiptOwner(route: string, scope?: ImageSetIntentScope) {
  if (!scope?.contextId || !scope.itemId) return "shared";
  const parts = route.split(":");
  if (parts[2] === "image-revisions" || parts[4] === "image-revisions") return "revision";
  if (parts[2] === "workflow" && parts[5] === "generate") return "image";
  return scope.group;
}

export function imageSetScopesConflict(a: ImageSetIntentScope, b: ImageSetIntentScope): boolean {
  if (a.rootId !== b.rootId) return a.rootId === "create" || b.rootId === "create";
  if (a.group === "shared" || b.group === "shared") return true;
  if (a.group !== b.group) return false;
  if (a.group === "review") return a.resourceId === b.resourceId;
  if (a.group === "image") return a.itemId === b.itemId;
  return a.contextId === b.contextId && a.itemId === b.itemId;
}

export function isImageSetIntentScope(value: unknown): value is ImageSetIntentScope {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const row = value as Record<string, unknown>;
  if (typeof row.rootId !== "string" || !["shared", "preparation", "image", "review"].includes(String(row.group))) return false;
  const id = (v: unknown) => typeof v === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(v);
  if (!["contextId", "itemId", "resourceId"].every((k) => row[k] === undefined || id(row[k]))) return false;
  return row.group === "shared" || id(row.contextId) && id(row.itemId) && (row.group !== "review" || id(row.resourceId));
}
