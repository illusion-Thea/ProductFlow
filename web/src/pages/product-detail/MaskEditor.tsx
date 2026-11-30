import { useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ExecutionIntentRecovery } from "../../components/ExecutionIntentRecovery";
import { api } from "../../lib/api";
import { executionErrorMessage } from "../../lib/executionErrors";
import { useI18n } from "../../lib/preferences";
import type { CompositeVersion, MaskRect, PrototypeTask } from "../../lib/types";
import { compositionBlocked } from "./compositionAdmission";
import { imagePoint, selectionRect } from "./maskSelection";

export function MaskEditor({ task, version, refresh }: {
  task: PrototypeTask; version: CompositeVersion; refresh: () => Promise<void>;
}) {
  const { t } = useI18n();
  const runtime = useQuery({ queryKey: ["runtime-config"], queryFn: api.getRuntimeConfig });
  const [prompt, setPrompt] = useState("");
  const [rect, setRect] = useState<MaskRect | null>(null);
  const [dimensions, setDimensions] = useState<[number, number] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [maskId, setMaskId] = useState("");
  const [accepted, setAccepted] = useState(false);
  const start = useRef<[number, number] | null>(null);
  const masks = (task.masks ?? []).filter((mask) => mask.parent_composite_id === version.id);
  const mask = masks.find((row) => row.id === maskId);
  const closed = ["cancelling", "cancelled"].includes(task.business_state);
  const blocked = closed || version.is_late || compositionBlocked(task.operations, version.attempt_id);
  const mutation = useMutation({ mutationFn: async (action: "prepare" | "confirm") => {
    if (action === "prepare" && rect && dimensions) {
      const result = await api.prepareMask(task, version.item_id, {
        base_artifact_id: version.base_artifact_id, parent_composite_id: version.id, prompt,
        preview_width: 1000, preview_height: 1000 * dimensions[1] / dimensions[0], rect,
      });
      setMaskId(result.id); setAccepted(false);
    } else if (action === "confirm" && mask) {
      await api.confirmMask(task, mask); setAccepted(true);
    }
  }, onSuccess: refresh, onError: () => { void refresh(); }, retry: false });
  const disabled = blocked || mutation.isPending;
  const field = "min-w-0 rounded border border-slate-300 bg-white p-2 dark:border-slate-600 dark:bg-slate-900";
  const button = "rounded border border-slate-300 px-3 py-2 disabled:opacity-40 dark:border-slate-600";
  const previewHeight = dimensions ? 1000 * dimensions[1] / dimensions[0] : 1000;
  const changed = () => { setMaskId(""); setAccepted(false); };
  return <section className="space-y-3 border-t border-slate-200 pt-3 dark:border-slate-700" data-testid="mask-editor">
    <h4 className="font-medium">{t("mask.title")}</h4><p>{t("mask.instructions")}</p>
    <div className="relative mx-auto max-w-sm select-none" data-testid="mask-canvas"
      onPointerDown={(event) => {
        if (disabled || !dimensions) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        start.current = imagePoint(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect());
        setRect(null); changed();
      }} onPointerMove={(event) => {
        if (start.current && !disabled) setRect(selectionRect(start.current, imagePoint(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect())));
      }} onPointerUp={(event) => {
        if (start.current && !disabled) setRect(selectionRect(start.current, imagePoint(event.clientX, event.clientY, event.currentTarget.getBoundingClientRect())));
        start.current = null;
      }} onPointerCancel={() => { start.current = null; setRect(null); }}>
      <img className="block h-auto w-full" draggable={false} alt={t("mask.base")}
        src={api.toApiUrl(`/api/prototype-tasks/${task.id}/items/${version.item_id}/bases/${version.base_artifact_id}/mask-preview`)}
        onLoad={(event) => { setDimensions([event.currentTarget.naturalWidth, event.currentTarget.naturalHeight]); setLoadError(false); }}
        onError={() => { setLoadError(true); setDimensions(null); }} />
      {rect && <div className="pointer-events-none absolute border-2 border-pink-600 bg-pink-400/25" style={{ left: `${rect.x / 10}%`, top: `${rect.y / previewHeight * 100}%`, width: `${rect.width / 10}%`, height: `${rect.height / previewHeight * 100}%` }} />}
    </div>
    {!dimensions && <p role="status">{t(loadError ? "mask.loadError" : "mask.loading")}</p>}
    {dimensions && <p>{t("mask.dimensions", { width: dimensions[0], height: dimensions[1] })}</p>}
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {(["x", "y", "width", "height"] as const).map((key) => <label className="grid gap-1" key={key}>{t(`mask.${key}`)}
        <input className={field} type="number" min={0} step={1} disabled={disabled} value={rect?.[key] ?? 0} onChange={(event) => {
          setRect({ ...(rect ?? { x: 0, y: 0, width: 0, height: 0 }), [key]: Number(event.target.value) }); changed();
        }} /></label>)}
    </div>
    <label className="grid gap-1">{t("mask.prompt")}<textarea className={field} value={prompt} disabled={disabled} maxLength={runtime.data?.image_session_prompt_max_length} onChange={(event) => { setPrompt(event.target.value); changed(); }} /></label>
    <button type="button" className={button} disabled={disabled || !dimensions || !rect?.width || !rect.height || !prompt.trim()} onClick={() => mutation.mutate("prepare")}>{t("mask.prepare")}</button>
    {masks.length > 0 && <label className="grid gap-1">{t("mask.saved")}<select className={field} value={maskId} disabled={disabled} onChange={(event) => { setMaskId(event.target.value); setAccepted(false); }}>
      <option value="">{t("mask.choose")}</option>{masks.map((row, index) => <option value={row.id} key={row.id}>{t("mask.version", { number: index + 1 })}</option>)}
    </select></label>}
    {mask && <div className="space-y-2" data-testid="mask-confirmation">
      <p className="whitespace-pre-wrap">{mask.prompt}</p>
      <img className="mx-auto max-h-40 border border-slate-400 bg-slate-400" src={api.toApiUrl(mask.alpha_url)} alt={t("mask.alpha")} />
      <p>{t("mask.checked", { width: mask.report.actual_size[0], height: mask.report.actual_size[1], pixels: mask.report.edited_pixels })}</p>
      <p>{t("mask.confirmText")}</p>
      <button type="button" className={button} disabled={disabled || accepted} onClick={() => mutation.mutate("confirm")}>{t("mask.confirm")}</button>
    </div>}
    {mutation.isPending && <p role="status">{t("mask.saving")}</p>}
    {accepted && <p role="status">{t("mask.accepted")}</p>}
    {blocked && <p>{t("mask.blocked")}</p>}
    {mutation.error && <p role="alert" className="text-red-700 dark:text-red-300">{executionErrorMessage(mutation.error, t)}</p>}
    <ExecutionIntentRecovery key={mutation.submittedAt} error={mutation.error} onRecovered={async () => { mutation.reset(); await refresh(); }} />
    {version.layout_report.mask_comparison != null && <p data-testid="mask-comparison">{t("mask.comparison", {
      inside: Number((version.layout_report.mask_comparison as Record<string, unknown>).inside_changed_pixels),
      outside: Number((version.layout_report.mask_comparison as Record<string, unknown>).outside_changed_pixels),
    })}</p>}
  </section>;
}
