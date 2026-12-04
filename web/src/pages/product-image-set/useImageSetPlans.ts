import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetDetail, ImageSetOverlayLayout, ImageSetPlanFieldName } from "../../lib/types";
import { editPlanField, editPlanLayout, planCacheKey, readPlanEditor, visiblePlans, type PlanEditor, type PlanView } from "./planDraft";
import { totalCount } from "./model";
import type { useImageSet } from "./useImageSet";

export function useImageSetPlans(state: ReturnType<typeof useImageSet>) {
  const { t } = useI18n();
  const queryClient = useQueryClient();
  const language = state.draft.language;
  const key = planCacheKey(state.id ?? "draft", language);
  const [editors, setEditors] = useState<Record<string, PlanEditor | null>>({});
  const [cacheError, setCacheError] = useState("");
  const [notice, setNotice] = useState("");
  const cached = useMemo(() => {
    try { return { editor: readPlanEditor(sessionStorage.getItem(key)), error: false }; }
    catch { return { editor: null, error: true }; }
  }, [key]);
  const editor = key in editors ? editors[key] : cached.editor;
  const damaged = !(key in editors) && cached.error;
  const query = useQuery({ queryKey: ["image-set-plan", state.id, language],
    queryFn: () => api.getImageSetPlan(state.id!, language), enabled: Boolean(state.id && state.loaded),
    retry: false, refetchOnWindowFocus: true });
  const version = query.data?.version ?? null;
  const conflict = Boolean(editor && query.data && editor.basePlanId !== (version?.id ?? null));
  const loaded = Boolean(query.data);
  const disabled = state.busy || state.locked || state.pending || !state.loaded || !loaded || damaged;
  const blocked = disabled || conflict || state.conflict;
  const plans = visiblePlans(state.draft, version, editor);

  function store(next: PlanEditor | null) {
    setEditors((current) => ({ ...current, [key]: next }));
    try {
      if (next) sessionStorage.setItem(key, JSON.stringify(next));
      else sessionStorage.removeItem(key);
      setCacheError("");
    } catch { setCacheError(t("sets.planCacheFailed")); }
  }
  function change(plan: PlanView, field: ImageSetPlanFieldName, text: string) {
    if (disabled) return;
    store(editPlanField(editor, version, plan, field, text));
    setNotice("");
  }
  function persist(generate: boolean, acknowledge = false, selectedVersionId?: string,
    afterSave?: (record: ImageSetDetail, planId: string) => Promise<void>) {
    if (blocked || !state.id || (generate && (!state.images.length || !totalCount(state.draft)))) return;
    state.planActions.perform(async () => {
      let record = await state.planActions.saveDraft();
      let expectedPlanId = version?.id ?? null;
      if (editor) {
        const saved = await api.saveImageSetPlan(record, editor.basePlanId, Object.values(editor.edits));
        queryClient.setQueryData(["image-set-plan", record.id, language], saved);
        expectedPlanId = saved.version?.id ?? null;
        store(null);
        record = { ...record, row_version: saved.row_version };
        state.planActions.adopt(record);
        void queryClient.invalidateQueries({ queryKey: ["image-set-plan-history", record.id, language] });
      }
      if (afterSave) {
        if (!expectedPlanId) throw new Error(t("sets.generation.needPlan"));
        await afterSave(record, expectedPlanId);
      } else if (selectedVersionId) {
        const selected = await api.selectImageSetPlan(record, expectedPlanId, selectedVersionId);
        queryClient.setQueryData(["image-set-plan", record.id, language], selected);
        state.planActions.adopt({ ...record, row_version: selected.row_version });
        void queryClient.invalidateQueries({ queryKey: ["image-set-plan-history", record.id, language] });
        setNotice(t("sets.planSelected"));
      } else if (generate) {
        state.planActions.applyStatus((await api.planImageSet(record, acknowledge)).status);
        setNotice("");
      } else setNotice(t("sets.planSaved"));
    });
  }
  return {
    plans, version, dirty: Boolean(editor), conflict, damaged, disabled, blocked, loaded, notice,
    stale: Boolean(query.data?.stale || (version && state.dirty)),
    error: cacheError || (damaged ? t("sets.planCacheDamaged") : query.error ? t("sets.planLoadFailed") : ""),
    change, save: () => persist(false), generate: (acknowledge = false) => persist(true, acknowledge),
    changeLayout: (plan: PlanView, layout: ImageSetOverlayLayout) => {
      if (!disabled) { store(editPlanLayout(editor, version, plan, layout)); setNotice(""); }
    },
    forGeneration: (callback: (record: ImageSetDetail, planId: string) => Promise<void>) => persist(false, false, undefined, callback),
    select: (selectedVersionId: string) => persist(false, false, selectedVersionId),
    reload: () => { if (!state.busy && !state.pending) { store(null); void query.refetch(); setNotice(""); } },
    discard: () => store(null),
  };
}
