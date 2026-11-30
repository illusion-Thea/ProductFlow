import { useState } from "react";
import { ExecutionIntentRecovery } from "../../components/ExecutionIntentRecovery";
import { api } from "../../lib/api";
import { executionErrorMessage } from "../../lib/executionErrors";
import { useI18n } from "../../lib/preferences";
import type { CompositionTemplate, PrototypeTask } from "../../lib/types";
import { CompositionEditor } from "./CompositionEditor";
import { MaskEditor } from "./MaskEditor";
import { compositionBlocked } from "./compositionAdmission";
import { usePrototypeComposition } from "./usePrototypeComposition";

export function PrototypeCompositionPanel({ task, templates, templatesReady, refresh }: {
  task: PrototypeTask; templates: CompositionTemplate[]; templatesReady: boolean; refresh: () => Promise<void>;
}) {
  const { t } = useI18n();
  const [itemId, setItemId] = useState(task.slots[0]?.id ?? "");
  const [versionId, setVersionId] = useState("");
  const [baseId, setBaseId] = useState("");
  const control = usePrototypeComposition(task, refresh);
  const versions = (task.composites ?? []).filter((row) => row.item_id === itemId);
  const version = versions.find((row) => row.id === versionId) ?? versions[0];
  const bases = task.artifacts.filter((row) => row.item_id === itemId && row.asset_kind === "base_image" && !row.is_late);
  const base = bases.find((row) => row.id === baseId) ?? bases.find((row) => row.id === version?.base_artifact_id) ?? bases[0];
  const template = templates.find((row) => row.id === version?.template_version_id) ?? templates[0];
  const drafts = (task.composition_drafts ?? []).filter((row) => row.item_id === itemId);
  const draft = drafts.find((row) => row.id === control.draftId) ?? drafts.filter((row) => !row.accepted_operation_id).at(-1);
  const slot = task.plans.find((plan) => plan.id === task.current_plan_id)?.slots.find((row) => row.item_id === itemId);
  const busy = control.mutation.isPending;
  const closed = ["cancelling", "cancelled"].includes(task.business_state);
  const creationRecovery = !closed && itemId ? api.getCompositionCreationRecovery(task.id, itemId) : null;
  const active = compositionBlocked(task.operations, base?.attempt_id);
  const draftActive = compositionBlocked(task.operations, task.artifacts.find((row) => row.id === draft?.base_artifact_id)?.attempt_id);
  const field = "min-w-0 rounded border border-slate-300 bg-white p-2 dark:border-slate-600 dark:bg-slate-900";
  return <section className="space-y-3 rounded border border-slate-200 p-3 dark:border-slate-700" data-testid="composition-panel">
    <h3 className="font-medium">{t("composition.title")}</h3><p>{t("composition.zeroCalls")}</p>
    <div className="flex flex-wrap gap-3">
      <label className="grid gap-1">{t("composition.item")}<select className={field} value={itemId} onChange={(event) => { setItemId(event.target.value); setVersionId(""); setBaseId(""); control.setDraftId(""); }}>
        {task.slots.map((row) => <option key={row.id} value={row.id}>{t("prototype.slot", { index: row.slot_index })}</option>)}
      </select></label>
      <label className="grid gap-1">{t("composition.history")}<select className={field} value={version?.id ?? ""} onChange={(event) => { setVersionId(event.target.value); setBaseId(""); }}>
        {!versions.length && <option value="">{t("composition.empty")}</option>}
        {versions.map((row) => <option key={row.id} value={row.id}>{t("composition.version", { number: row.version_no })}{row.is_late ? ` · ${t("prototype.late")}` : ""}</option>)}
      </select></label>
      <label className="grid gap-1">{t("prototype.base")}<select className={field} value={base?.id ?? ""} onChange={(event) => setBaseId(event.target.value)}>
        {!bases.length && <option value="">{t("composition.noBase")}</option>}
        {bases.map((row, index) => <option key={row.id} value={row.id}>{t("composition.baseVersion", { number: index + 1 })}</option>)}
      </select></label>
      {drafts.length > 0 && <label className="grid gap-1">{t("composition.drafts")}<select className={field} disabled={busy} value={draft?.id ?? ""} onChange={(event) => control.setDraftId(event.target.value)}>
        <option value="">{t("composition.chooseDraft")}</option>
        {drafts.map((row, index) => <option key={row.id} value={row.id}>{t("composition.draftVersion", { number: index + 1 })}</option>)}
      </select></label>}
    </div>
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="space-y-2">
        {version ? <>
          <img className="mx-auto max-h-[440px] w-full object-contain" src={api.toApiUrl(version.content_url)} alt={t("composition.preview", { number: version.version_no })} />
          <p>{t("composition.version", { number: version.version_no })} · {version.width} × {version.height}</p>
          <a className="inline-block rounded border border-slate-300 px-3 py-2 dark:border-slate-600" href={api.toApiUrl(version.download_url)} download>{t("composition.download")}</a>
        </> : <p className="rounded bg-slate-50 p-6 dark:bg-slate-800">{t("composition.empty")}</p>}
      </div>
      <div className="space-y-3">
        {(control.mutation.error ?? creationRecovery) && <p role="alert" className="text-red-700 dark:text-red-300">{executionErrorMessage(control.mutation.error ?? creationRecovery, t)}</p>}
        <ExecutionIntentRecovery key={control.mutation.submittedAt} error={creationRecovery ?? control.mutation.error} onRecovered={async () => {
          if (draft) control.setDraftId(draft.id);
          control.mutation.reset(); await refresh();
        }} />
        <button type="button" className="rounded border border-slate-300 px-3 py-2 disabled:opacity-40 dark:border-slate-600" disabled={busy || closed || active || !templatesReady || !base || !template || !slot} onClick={() => {
          if (!templatesReady || !base || !template || !slot) return;
          if (draft) control.setDraftId(draft.id);
          const parent = version?.base_artifact_id === base.id ? version : undefined;
          control.mutation.mutate({ action: "create", itemId, input: {
            base_artifact_id: base.id, parent_composite_id: parent?.id ?? null, content_language: task.draft_content_language,
            copy_payload: parent?.copy_payload ?? slot.copy_payload, template_version_id: template.id,
            parameters: parent?.parameters ?? template.defaults,
          } });
        }}>{t("composition.edit")}</button>
        {draft && <CompositionEditor key={draft.id} draft={draft} disabled={busy || closed || draftActive}
          onSave={(copy, parameters) => control.mutation.mutate({ action: "save", draft, copy, parameters })}
          onPreflight={() => control.mutation.mutate({ action: "preflight", draft })}
          onConfirm={() => control.mutation.mutate({ action: "confirm", draft })} />}
      </div>
    </div>
    {version && <MaskEditor key={version.id} task={task} version={version} refresh={refresh} />}
  </section>;
}
