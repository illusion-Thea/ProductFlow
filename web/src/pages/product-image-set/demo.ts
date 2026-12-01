import type { TranslationKey } from "../../lib/i18n";
import type { ResultItem } from "./model";

// Labelled UI fixtures, never business records or model results.
export function createDemoResults(t: (key: TranslationKey) => string, colors: { background: string; border: string; text: string }): ResultItem[] {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="640" viewBox="0 0 640 640"><rect width="640" height="640" fill="${colors.background}"/><g fill="none" stroke="${colors.border}" stroke-width="5" stroke-linejoin="round"><rect x="184" y="148" width="272" height="280" rx="12"/><circle cx="257" cy="230" r="24"/><path d="m184 358 91-94 89 93 42-41 50 50"/></g><text x="320" y="498" text-anchor="middle" font-family="sans-serif" font-size="22" fill="${colors.text}">${t("sets.demoImage")}</text></svg>`;
  const image = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  const kinds = ["selling", "selling", "scene", "white", "detail", "detail"] as const;
  const statuses = ["ready", "running", "failed", "queued", "ready", "cancelled"] as const;
  return kinds.map((kind, index) => ({
    id: `demo-${index}`, kind, number: index === 1 || index === 5 ? 2 : 1,
    status: statuses[index], width: 2048, height: 2048, selected: index === 0 ? 2 : 1,
    versions: statuses[index] === "ready" ? Array.from({ length: index === 0 ? 2 : 1 }, (_, n) => ({
      id: n + 1, image, prompt: t("sets.demoPrompt"), copy: t("sets.demoCopy"), feedback: "undecided" as const,
    })) : [],
  }));
}
