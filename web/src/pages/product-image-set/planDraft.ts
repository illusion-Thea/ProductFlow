import type { ImageSetPlanEdit, ImageSetPlanEntry, ImageSetPlanField, ImageSetPlanFieldName, ImageSetPlanVersion } from "../../lib/types";
import { isPlanEntry } from "../../lib/imageSetPlanContracts";
import { isOverlayLayout } from "../../lib/imageSetGenerationContracts";
import type { ImageSetOverlayLayout } from "../../lib/types";
import { KINDS, buildPlans, type Draft, type Plan } from "./model";

export const PLAN_FIELDS = ["purpose", "copy", "prompt"] as const;
export interface PlanEditor { basePlanId: string | null; base: ImageSetPlanEntry[]; edits: Record<string, ImageSetPlanEdit> }
export interface PlanView extends Plan { fields: Record<ImageSetPlanFieldName, ImageSetPlanField>; layout: ImageSetOverlayLayout | null }
export const planKey = (entry: { kind: string; number: number }) => `${entry.kind}-${entry.number}`;
export const planCacheKey = (id: string, language: string) => `productflow.image-set.plan:${id}:${language}`;
const emptyField = (): ImageSetPlanField => ({ text: "", user_locked: false, origin: "empty", sources: [], unknowns: [] });

export function readPlanEditor(raw: string | null): PlanEditor | null {
  if (!raw) return null;
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object") throw new Error("invalid_plan_cache");
  const item = value as PlanEditor;
  if (!(item.basePlanId === null || typeof item.basePlanId === "string") || !Array.isArray(item.base)
    || !item.edits || typeof item.edits !== "object" || Array.isArray(item.edits)) throw new Error("invalid_plan_cache");
  const positions = [...item.base, ...Object.values(item.edits)];
  if (positions.some((entry) => !entry || !KINDS.includes(entry.kind) || !Number.isInteger(entry.number)
    || entry.number < 1 || entry.number > 10)) throw new Error("invalid_plan_cache");
  if (!item.base.every(isPlanEntry)) throw new Error("invalid_plan_cache");
  if (Object.entries(item.edits).some(([key, entry]) => key !== planKey(entry)
    || PLAN_FIELDS.some((field) => typeof entry[field] !== "string") || !Array.isArray(entry.release_fields)
    || entry.release_fields.some((field) => !PLAN_FIELDS.includes(field))
    || (entry.layout != null && !isOverlayLayout(entry.layout)))) throw new Error("invalid_plan_cache");
  return item;
}

export function visiblePlans(draft: Draft, version: ImageSetPlanVersion | null, editor: PlanEditor | null): PlanView[] {
  const base = new Map((editor?.base ?? version?.document.items ?? []).map((entry) => [planKey(entry), entry]));
  return buildPlans(draft, {}).map((position) => {
    const entry = base.get(position.id);
    const edit = editor?.edits[position.id];
    const fields = Object.fromEntries(PLAN_FIELDS.map((field) => {
      const original = entry?.[field] ?? emptyField();
      const text = edit?.[field] ?? original.text;
      const changed = text !== original.text;
      return [field, { ...original, text, user_locked: false,
        origin: changed ? "manual" : original.origin, sources: changed ? [] : original.sources }];
    })) as PlanView["fields"];
    const layout = edit && "layout" in edit ? edit.layout ?? null : entry?.layout ?? null;
    return { ...position, purpose: fields.purpose.text, copy: fields.copy.text, prompt: fields.prompt.text, fields, layout };
  });
}

export function editPlanLayout(editor: PlanEditor | null, version: ImageSetPlanVersion | null, plan: PlanView, layout: ImageSetOverlayLayout): PlanEditor {
  const next = editPlanField(editor, version, plan, "copy", plan.copy);
  return { ...next, edits: { ...next.edits, [plan.id]: { ...next.edits[plan.id], layout } } };
}

export function editPlanField(
  editor: PlanEditor | null, version: ImageSetPlanVersion | null, plan: PlanView,
  field: ImageSetPlanFieldName, text: string,
): PlanEditor {
  const current = editor ?? { basePlanId: version?.id ?? null, base: version?.document.items ?? [], edits: {} };
  const original = current.edits[plan.id] ?? { kind: plan.kind, number: plan.number,
    purpose: plan.purpose, copy: plan.copy, prompt: plan.prompt, release_fields: [] };
  return { ...current, edits: { ...current.edits, [plan.id]: { ...original, [field]: text, release_fields: [] } } };
}
