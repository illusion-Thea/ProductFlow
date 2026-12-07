import {
  DEFAULT_IMAGE_GENERATION_MAX_DIMENSION, IMAGE_GENERATION_MIN_DIMENSION,
  IMAGE_GENERATION_DIMENSION_MULTIPLE,
} from "../../lib/imageSizes";
import type { ImageSetDraft } from "../../lib/types";

export const INFO_FIELDS = ["name", "audience", "sellingPoints", "profile", "craft", "experience", "styling"] as const;
export const KINDS = ["selling", "scene", "white", "detail"] as const;
export const LANGUAGES = ["zh", "ms", "id", "fil"] as const;
export const MARKETS = ["ID", "MY", "PH"] as const;
export const RATIOS = ["1:1", "2:3", "3:4", "3:2", "custom"] as const;
export type Kind = typeof KINDS[number];
export type Group = "main" | "detail";
export type Info = Record<typeof INFO_FIELDS[number], string>;
export interface Size { width: number; height: number; ratio: typeof RATIOS[number]; locked: boolean }
export type Draft = ImageSetDraft;
export interface Plan { id: string; kind: Kind; number: number; purpose: string; prompt: string; copy: string }
export type Feedback = "undecided" | "adopted" | "discarded";
export interface Version { id: number; image: string; prompt: string; copy: string; feedback: Feedback }
export interface ResultItem {
  id: string; kind: Kind; number: number;
  status: "ready" | "queued" | "running" | "failed" | "cancelled";
  width: number; height: number; versions: Version[]; selected: number;
}
export interface LocalImage {
  id: string; name: string; url: string;
  originalBytes?: number; processedBytes?: number; width?: number; height?: number;
}

export const groupOf = (kind: Kind): Group => kind === "detail" ? "detail" : "main";
export function createDraft(): Draft {
  const size: Size = { width: 2048, height: 2048, ratio: "1:1", locked: true };
  return {
    platform: "TikTok Shop", market: "ID", language: "zh",
    info: { name: "", audience: "", sellingPoints: "", profile: "", craft: "", experience: "", styling: "" },
    groups: { main: true, detail: true },
    types: { selling: { enabled: true, count: 3 }, scene: { enabled: true, count: 2 },
      white: { enabled: true, count: 1 }, detail: { enabled: true, count: 4 } },
    sizes: { main: { ...size }, detail: { ...size } },
  };
}
export function activeKinds(draft: Draft) {
  return KINDS.filter((kind) => draft.groups[groupOf(kind)] && draft.types[kind].enabled);
}
export function totalCount(draft: Draft) {
  return activeKinds(draft).reduce((sum, kind) => sum + draft.types[kind].count, 0);
}
export function validCounts(draft: Draft) {
  return KINDS.every((kind) => Number.isInteger(draft.types[kind].count) && draft.types[kind].count >= 1
    && draft.types[kind].count <= 10) && totalCount(draft) <= 10;
}
// Preserve edits even when a type is temporarily disabled or its count is reduced.
export function buildPlans(draft: Draft, saved: Record<string, Plan>): Plan[] {
  return activeKinds(draft).flatMap((kind) => Array.from({ length: draft.types[kind].count }, (_, index) => {
    const id = `${kind}-${index + 1}`;
    return saved[id] ?? { id, kind, number: index + 1, purpose: "", prompt: "", copy: "" };
  }));
}
export function validSize(width: string, height: string, max = DEFAULT_IMAGE_GENERATION_MAX_DIMENSION) {
  return [width, height].every((value) => /^\d+$/.test(value) && Number.isSafeInteger(Number(value))
    && Number(value) >= IMAGE_GENERATION_MIN_DIMENSION && Number(value) <= max
    && Number(value) % IMAGE_GENERATION_DIMENSION_MULTIPLE === 0);
}
export function linkedDimension(value: string, numerator: number, denominator: number): string {
  if (!/^\d+$/.test(value) || denominator <= 0) return "";
  return String(Math.round(Number(value) * numerator / denominator));
}
export function validImage(file: Pick<File, "type" | "size">) {
  return ["image/png", "image/jpeg", "image/webp"].includes(file.type) && Number.isFinite(file.size) && file.size > 0;
}
export function updateFeedback(item: ResultItem, feedback: Feedback): ResultItem {
  return { ...item, versions: item.versions.map((version) => version.id === item.selected ? { ...version, feedback } : version) };
}
export function addDemoVersion(item: ResultItem, prompt: string, copy: string): ResultItem {
  const source = item.versions.find((version) => version.id === item.selected);
  if (!source || (source.prompt === prompt && source.copy === copy)) return item;
  const id = Math.max(...item.versions.map((version) => version.id)) + 1;
  return { ...item, selected: id, versions: [...item.versions, { ...source, id, prompt, copy, feedback: "undecided" }] };
}
