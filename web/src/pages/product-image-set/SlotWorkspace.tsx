import { useState, type ReactNode } from "react";
import { Alert, Button, Empty, Flex, Input, Tag, Typography, theme } from "antd";
import { ChevronLeft, ChevronRight, Layers, Sparkles } from "lucide-react";
import { useI18n } from "../../lib/preferences";
import { groupOf } from "./model";
import type { PlanView } from "./planDraft";
import type { useImageSet } from "./useImageSet";
import type { useImageSetPlans } from "./useImageSetPlans";
import { ImageStage, ImageWorkbench, SlotTile } from "./ImageWorkbench";

export function SlotEditor({ title, index, count, copy, prompt, disabled, readOnly = false, busy, confirmDisabled, saveDisabled,
  onCopy, onPrompt, onPrevious, onNext, onSave, onConfirm, children }: {
  title: string; index: number; count: number; copy: string; prompt: string; disabled: boolean; readOnly?: boolean;
  busy?: boolean; confirmDisabled?: boolean; saveDisabled?: boolean; onCopy?: (value: string) => void; onPrompt?: (value: string) => void;
  onPrevious: () => void; onNext: () => void; onSave?: () => void; onConfirm?: () => void; children?: ReactNode;
}) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  return <aside className="set-slot-editor" aria-label={t("sets.slot.title")} style={{ background: token.colorBgContainer,
    borderColor: token.colorBorderSecondary }}>
    <Flex justify="space-between" align="center" className="set-slot-editor-heading"><Typography.Title level={5} style={{ margin: 0 }}>{t("sets.slot.title")}</Typography.Title>
      <Typography.Text type="secondary">{t("sets.slot.index", { index: index + 1, count })}</Typography.Text></Flex>
    <div className="set-slot-fields">
    <Typography.Text strong>{title}</Typography.Text>
    {children}
    <label htmlFor="slot-copy"><Typography.Text strong>{t("sets.copy")}</Typography.Text></label>
    <Input.TextArea id="slot-copy" value={copy} rows={3} disabled={disabled} readOnly={readOnly}
      onChange={(event) => onCopy?.(event.target.value)} placeholder={t("sets.slot.copyHint")} />
    {!readOnly && <Typography.Text type="secondary" className="set-field-hint">{t("sets.slot.copyHint")}</Typography.Text>}
    <label htmlFor="slot-prompt"><Typography.Text strong>{t("sets.slot.prompt")}</Typography.Text></label>
    <Input.TextArea id="slot-prompt" value={prompt} rows={6} disabled={disabled} readOnly={readOnly}
      onChange={(event) => onPrompt?.(event.target.value)} placeholder={t("sets.promptPlaceholder")} />
    {!readOnly && !prompt.trim() && <Typography.Text type="secondary">{t("sets.slot.noPrompt")}</Typography.Text>}
    </div>
    <div className="set-slot-controls">
    {!readOnly && <>
      <Button onClick={onSave} disabled={disabled || saveDisabled} loading={busy}>{t("sets.slot.save")}</Button>
      <Button type="primary" size="large" icon={<Sparkles size={16} aria-hidden />} onClick={onConfirm} loading={busy}
        disabled={disabled || confirmDisabled || !prompt.trim()}>{t("sets.slot.confirm")}</Button>
      <Typography.Text type="secondary" className="set-confirm-hint">{t("sets.workspace.onlyCurrent")}</Typography.Text>
    </>}
    <Flex justify="space-between" gap="small">
      <Button onClick={onPrevious} disabled={index === 0} icon={<ChevronLeft size={14} aria-hidden />}>{t("sets.slot.previous")}</Button>
      <Button onClick={onNext} disabled={index >= count - 1} icon={<ChevronRight size={14} aria-hidden />}>{t("sets.slot.next")}</Button>
    </Flex>
    </div>
  </aside>;
}

export function PlanSlotWorkspace({ state, planning, canStart, hasRound, onGeneratePlan, onHistory, onReload,
  onConfirm, onBack, workflowEntry }: {
  state: ReturnType<typeof useImageSet>; planning: ReturnType<typeof useImageSetPlans>; canStart: boolean; hasRound: boolean;
  onGeneratePlan: () => void; onHistory: () => void; onReload: () => void;
  onConfirm: (plan: PlanView) => void; onBack: () => void;
  workflowEntry?: ReactNode;
}) {
  const { t } = useI18n();
  const [selected, setSelected] = useState<string | null>(null);
  const plans = planning.plans;
  const native = planning.version?.document.render_mode === "native";
  const styleBrief = planning.version?.document.style_brief;
  const index = Math.max(0, plans.findIndex((plan) => plan.id === selected));
  const current = plans[index];
  return <ImageWorkbench count={plans.length} toolbar={<>
        <Tag>{t("sets.workspace.draft")}</Tag><Flex gap="small" wrap className="set-workbench-end">
          {workflowEntry}
          <Button onClick={onGeneratePlan} disabled={planning.blocked || !state.images.length} loading={state.busy}>{t(planning.version ? "sets.replan" : "sets.plan")}</Button>
          <Button icon={<Layers size={16} aria-hidden />} onClick={onHistory} disabled={!state.id}>{t("sets.workspace.versions")}</Button>
          {hasRound && <Button onClick={onBack}>{t("sets.slot.back")}</Button>}
        </Flex></>} notices={<>
      {(planning.error || state.error) && <Alert type="error" title={planning.error || state.error} showIcon role="alert" />}
      {planning.notice && <Alert type="success" title={planning.notice} showIcon />}
      {(planning.conflict || planning.damaged || planning.stale) && <Alert type="warning"
        title={t(planning.stale ? "sets.planStale" : "sets.planConflict")} action={<Button onClick={onReload} disabled={state.busy || state.pending}>{t("sets.reloadPlan")}</Button>} />}
      {hasRound && !canStart && <Alert type="info" title={t("sets.slot.activeRound")} />}</>}
      slots={(openEditor) => plans.map((plan) => <SlotTile key={plan.id}
          title={`${t(`sets.kind.${plan.kind}`)} ${plan.number}`} selected={plan.id === current.id}
          image={state.images[0]?.url} status={t("sets.slot.pending")}
          onClick={() => { setSelected(plan.id); openEditor(); }} />)}
      stage={current ? <ImageStage key={current.id} title={`${t(`sets.kind.${current.kind}`)} ${current.number}`}
        width={state.draft.sizes[groupOf(current.kind)].width} height={state.draft.sizes[groupOf(current.kind)].height}
        src={state.images[0]?.url} reference hint={t("sets.workspace.pending")} />
        : <div className="set-workbench-empty"><Empty description={t("sets.slot.blank")} /></div>}
      editor={current && <SlotEditor title={`${t(`sets.kind.${current.kind}`)} ${current.number}`} index={index} count={plans.length}
          copy={current.copy} prompt={current.prompt} disabled={planning.disabled} busy={state.busy}
          confirmDisabled={planning.blocked || !canStart || !state.images.length}
          onCopy={(value) => planning.change(current, "copy", value)} onPrompt={(value) => planning.change(current, "prompt", value)}
          onSave={planning.save} onConfirm={() => onConfirm(current)}
          onPrevious={() => setSelected(plans[index - 1].id)} onNext={() => setSelected(plans[index + 1].id)}>
          <Typography.Text type="secondary">{t("sets.slot.language", { language: t(`sets.language.${state.draft.language}`) })}</Typography.Text>
          {native && <Typography.Text type="secondary">{t("sets.native.planHint")}</Typography.Text>}
          {native && styleBrief && <Typography.Paragraph ellipsis={{ rows: 2, expandable: true, symbol: t("sets.expand") }}
            style={{ margin: 0 }}><Typography.Text strong>{t("sets.native.style")}：</Typography.Text>{styleBrief}</Typography.Paragraph>}
          {(planning.dirty || state.dirty) && <Typography.Text type="secondary">{t("sets.unsaved")}</Typography.Text>}
        </SlotEditor>} />;
}
