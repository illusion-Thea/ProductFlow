import { Alert, Button, Card, Collapse, Drawer, Flex, Form, Input, Spin, Tag, Tooltip, Typography } from "antd";
import { useI18n } from "../../lib/preferences";
import type { ImageSetOverlayLayout, ImageSetPlanFieldName, ImageSetStatus } from "../../lib/types";
import { groupOf, type Draft } from "./model";
import { PLAN_FIELDS, type PlanView } from "./planDraft";
import { PlanSources } from "./PlanSources";
import { OverlayLayoutFields } from "./OverlayLayoutFields";
import { layoutFits, manualLayout } from "./overlayLayout";

interface Props {
  open: boolean; id: string | null; draft: Draft; plans: PlanView[]; loaded: boolean; disabled: boolean; blocked: boolean;
  dirty: boolean; stale: boolean; conflict: boolean; hasVersion: boolean; error: string; notice: string; busy: boolean; pending: boolean;
  active: boolean; status?: ImageSetStatus; onChange: (plan: PlanView, field: ImageSetPlanFieldName, text: string) => void;
  onClose: () => void; onSave: () => void; onGenerate: () => void; onCancel: () => void; onReload: () => void; onHistory: () => void; onResolve: () => void;
  onLayout: (plan: PlanView, layout: ImageSetOverlayLayout) => void; onConfirm: () => void; generationBlocked: boolean;
}
export function PlanDrawer({ open, id, draft, plans, loaded, disabled, blocked, dirty, stale, conflict, hasVersion,
  error, notice, busy, pending, active, status, onChange, onClose, onSave, onGenerate, onCancel, onReload, onHistory, onResolve,
  onLayout, onConfirm, generationBlocked }: Props) {
  const { t } = useI18n();
  const ready = plans.length > 0 && plans.every((plan) => {
    const size = draft.sizes[groupOf(plan.kind)];
    return plan.purpose.trim() && plan.prompt.trim() && plan.layout && layoutFits(plan.layout, size.width, size.height);
  });
  const missingContent = plans.some((plan) => !plan.purpose.trim() || !plan.prompt.trim());
  return <Drawer open={open} onClose={onClose} size={680} title={t("sets.planTitle")}
    styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}
    footer={<Flex justify="space-between" gap="small"><Button onClick={onClose}>{t("sets.back")}</Button>
      <Tooltip title={generationBlocked ? t("sets.generation.busy") : !ready ? t("sets.generation.needPlan") : undefined}>
        <span><Button type="primary" disabled={blocked || !ready || generationBlocked} onClick={onConfirm} loading={busy}>
        {t("sets.confirmGenerate", { count: plans.length })}</Button></span></Tooltip></Flex>}>
    <Flex vertical gap="middle">
      <Alert type="info" showIcon title={t("sets.planNotice")} />
      <Flex gap="small" wrap>
        <Button type="primary" loading={busy} disabled={blocked || !plans.length}
          onClick={onGenerate}>{t(hasVersion ? "sets.replan" : "sets.plan")}</Button>
        <Button disabled={blocked || !dirty} onClick={onSave}>{t("sets.savePlan")}</Button>
        <Button disabled={!id} onClick={onHistory}>{t("sets.planHistory")}</Button>
      </Flex>
      {!loaded && <Spin />}
      {loaded && !active && missingContent && <Alert type="info" showIcon
        title={t("sets.planContentMissing")} description={t("sets.planContentMissingHelp")} />}
      {dirty && <Typography.Text type="secondary">{t("sets.unsavedPlan")}</Typography.Text>}
      {notice && <Alert type="success" title={notice} showIcon />}
      {error && <Alert type="error" title={error} showIcon role="alert" />}
      {pending && <Alert type="warning" title={t("sets.pendingWrite")} showIcon
        description={<Button loading={busy} onClick={onResolve}>{t("sets.resolveWrite")}</Button>} />}
      {conflict && <Alert type="warning" title={t("sets.planConflict")} showIcon
        description={<Button disabled={busy || pending} onClick={onReload}>{t("sets.reloadPlan")}</Button>} />}
      {stale && <Alert type="warning" title={t("sets.planStale")} showIcon />}
      {status?.operation?.text_task === "planning" && <Alert showIcon type={status.operation.error ? "warning" : "info"}
        title={t(`sets.planning.${status.operation.cancel_requested ? "cancelled" : status.operation.state}`)}
        description={<Flex vertical gap="small">
          {status.operation.error || (status.operation.is_mock ? t("sets.planningMock") : null)}
          {status.operation.state === "succeeded" && <Button onClick={onHistory}>{t("sets.choosePlan")}</Button>}
        </Flex>} />}
      {active && <Alert type="info" showIcon title={t(status?.active_planning_operation_id ? "sets.planningLocked" : "sets.analysisLocked")}
        description={<Button disabled={busy || pending} onClick={onCancel}>
          {t(status?.active_planning_operation_id ? "sets.cancelPlanning" : "sets.cancelAnalysis")}</Button>} />}
      <Typography.Text>{t("sets.planSummary", { count: plans.length, platform: draft.platform, language: t(`sets.language.${draft.language}`) })}</Typography.Text>
      {plans.map((plan) => <Card key={plan.id} size="small" title={`${t(`sets.kind.${plan.kind}`)} ${plan.number}`}
        extra={<Tag>{draft.sizes[groupOf(plan.kind)].width} × {draft.sizes[groupOf(plan.kind)].height}</Tag>}>
        <Form layout="vertical">
          <Form.Item label={t("sets.purpose")} htmlFor={`plan-purpose-${plan.id}`}>
            <Input id={`plan-purpose-${plan.id}`} value={plan.purpose} disabled={disabled}
              onChange={(e) => onChange(plan, "purpose", e.target.value)} />
          </Form.Item>
          <Form.Item label={`${t("sets.copy")} · ${t(`sets.language.${draft.language}`)}`} htmlFor={`plan-copy-${plan.id}`}>
            <Input.TextArea id={`plan-copy-${plan.id}`} value={plan.copy} autoSize={{ minRows: 2, maxRows: 6 }}
              disabled={disabled} placeholder={t("sets.copyPlaceholder")} onChange={(e) => onChange(plan, "copy", e.target.value)} />
          </Form.Item>
          <Collapse items={[{ key: "prompt", label: t("sets.prompt"), children:
            <Input.TextArea aria-label={`${t("sets.prompt")} ${t(`sets.kind.${plan.kind}`)} ${plan.number}`} value={plan.prompt}
              disabled={disabled} autoSize={{ minRows: 4, maxRows: 12 }} placeholder={t("sets.promptPlaceholder")}
              onChange={(e) => onChange(plan, "prompt", e.target.value)} />,
          }]} />
          <Collapse style={{ marginTop: 12 }} items={[{ key: "layout", label: t("sets.layout.title"), children: plan.layout
            ? <OverlayLayoutFields idPrefix={`plan-layout-${plan.id}`} value={plan.layout} disabled={disabled} planning
              width={draft.sizes[groupOf(plan.kind)].width} height={draft.sizes[groupOf(plan.kind)].height}
              onChange={(layout) => onLayout(plan, layout)} />
            : <Alert type="warning" showIcon title={t("sets.layout.missing")} description={
              <Button disabled={disabled} onClick={() => {
                const size = draft.sizes[groupOf(plan.kind)]; onLayout(plan, manualLayout(size.width, size.height));
              }}>{t("sets.layout.add")}</Button>} />,
          }]} />
          <Flex vertical gap="small" style={{ marginTop: 12 }}>
            {PLAN_FIELDS.map((field) => <Flex key={field} gap="small" align="center" wrap>
              <Typography.Text type="secondary">{t(`sets.${field}`)}</Typography.Text>
              <Tag>{t(plan.fields[field].origin === "manual" ? "sets.manualEdited" : "sets.planFieldAI")}</Tag>
            </Flex>)}
            {id && <Collapse items={[{ key: "sources", label: t("sets.planSources"), children:
              <Flex vertical gap="middle">{PLAN_FIELDS.map((field) => <section key={field}>
                <Typography.Text strong>{t(`sets.${field}`)}</Typography.Text>
                <PlanSources id={id} section={plan.fields[field]} />
              </section>)}</Flex>,
            }]} />}
          </Flex>
        </Form>
      </Card>)}
    </Flex>
  </Drawer>;
}
