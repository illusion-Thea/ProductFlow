import { useState } from "react";
import { useI18n } from "../../lib/preferences";
import { executionErrorMessage } from "../../lib/executionErrors";
import type { CompositionDraft, CompositionParameters, CopyPayloadV2 } from "../../lib/types";
import { compositionText, editCompositionText } from "./compositionText";

const field = "min-w-0 rounded border border-slate-300 bg-white px-2 py-1 dark:border-slate-600 dark:bg-slate-900";
const button = "rounded border border-slate-300 px-3 py-2 disabled:opacity-40 dark:border-slate-600";
const numericFields = ["font_size", "padding", "text_height", "line_spacing", "block_spacing"] as const;

export function CompositionEditor({ draft, disabled, onSave, onPreflight, onConfirm }: {
  draft: CompositionDraft; disabled: boolean;
  onSave: (copy: CopyPayloadV2, parameters: CompositionParameters) => void;
  onPreflight: () => void; onConfirm: () => void;
}) {
  const { t } = useI18n();
  const [copy, setCopy] = useState(draft.copy_payload);
  const [parameters, setParameters] = useState(draft.parameters);
  // Keep the initial field list so erasing a field cannot hide its editor.
  const [fields] = useState(() => compositionText(draft.copy_payload));
  const changed = JSON.stringify(copy) !== JSON.stringify(draft.copy_payload) || JSON.stringify(parameters) !== JSON.stringify(draft.parameters);
  const accepted = Boolean(draft.accepted_operation_id);
  return <div className="space-y-3" data-testid="composition-editor" data-draft-id={draft.id}>
    <p>{t("composition.confirmLanguage", { language: t(`prototype.language.${draft.content_language}`) })}</p>
    <fieldset disabled={disabled || accepted} className="space-y-3 disabled:opacity-60">
      <legend>{t("composition.printedText")}</legend>
      {fields.map((block, index) => <label className="grid gap-1" key={block.id}>
        {t("composition.textBlock", { index: index + 1 })}
        <textarea className={field} rows={2} value={compositionText(copy).find((item) => item.id === block.id)?.text ?? ""}
          onChange={(event) => setCopy((old) => editCompositionText(old, block.id, event.target.value))} />
      </label>)}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {numericFields.map((key) => <label key={key} className="grid gap-1">{t(`composition.${key}`)}
          <input className={field} type="number" value={parameters[key]} onChange={(event) => setParameters((old) => ({ ...old, [key]: Number(event.target.value) }))} />
        </label>)}
        {(["text_color", "background_color"] as const).map((key) => <label key={key} className="grid gap-1">{t(`composition.${key}`)}
          <input className={field} type="color" value={parameters[key]} onChange={(event) => setParameters((old) => ({ ...old, [key]: event.target.value }))} />
        </label>)}
        <label className="grid gap-1">{t("composition.align")}<select className={field} value={parameters.align}
          onChange={(event) => setParameters((old) => ({ ...old, align: event.target.value as CompositionParameters["align"] }))}>
          {(["left", "center", "right"] as const).map((key) => <option key={key} value={key}>{t(`composition.${key}`)}</option>)}
        </select></label>
      </div>
    </fieldset>
    {changed && <p>{t("composition.unsaved")}</p>}
    {!changed && draft.preflight && <div role="status">
      <p>{t(draft.preflight.ready ? "composition.ready" : "composition.failed")}</p>
      {draft.preflight.diagnostics.map((diagnostic, index) => <p key={index} className="break-words text-red-700 dark:text-red-300">
        {executionErrorMessage(new Error(diagnostic.code), t)} · {diagnostic.field}
        {diagnostic.context?.codepoint != null && ` · ${String(diagnostic.context.codepoint)}`}
      </p>)}
    </div>}
    {accepted ? <p role="status">{t("composition.submitted")}</p> : <div className="flex flex-wrap gap-2">
      <button type="button" className={button} disabled={disabled || !changed} onClick={() => onSave(copy, parameters)}>{t("composition.save")}</button>
      <button type="button" className={button} disabled={disabled || changed} onClick={onPreflight}>{t("composition.preflight")}</button>
      <button type="button" className={button} disabled={disabled || changed || !draft.preflight?.ready} onClick={onConfirm}>{t("composition.confirm")}</button>
    </div>}
  </div>;
}
