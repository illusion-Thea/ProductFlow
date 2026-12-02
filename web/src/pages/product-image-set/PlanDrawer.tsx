import { Alert, Button, Card, Collapse, Drawer, Flex, Form, Input, Spin, Tag, Tooltip, Typography } from "antd";
import { useI18n } from "../../lib/preferences";
import type { ImageSetPlanFieldName, ImageSetStatus } from "../../lib/types";
import { groupOf, type Draft } from "./model";
import { PLAN_FIELDS, type PlanView } from "./planDraft";
import { PlanSources } from "./PlanSources";

interface Props {
  open: boolean; id: string | null; draft: Draft; plans: PlanView[]; loaded: boolean; disabled: boolean; blocked: boolean;
  dirty: boolean; stale: boolean; conflict: boolean; hasVersion: boolean; error: string; notice: string; busy: boolean; pending: boolean;
  active: boolean; status?: ImageSetStatus; onChange: (plan: PlanView, field: ImageSetPlanFieldName, text: string, release?: boolean) => void;
  onClose: () => void; onSave: () => void; onGenerate: () => void; onCancel: () => void; onReload: () => void; onHistory: () => void; onResolve: () => void;
}
export function PlanDrawer({ open, id, draft, plans, loaded, disabled, blocked, dirty, stale, conflict, hasVersion,
  error, notice, busy, pending, active, status, onChange, onClose, onSave, onGenerate, onCancel, onReload, onHistory, onResolve }: Props) {
  const { t } = useI18n();
  return <Drawer open={open} onClose={onClose} size={680} title={t("sets.planTitle")}
    styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}
    footer={<Flex justify="space-between" gap="small"><Button onClick={onClose}>{t("sets.back")}</Button>
      <Tooltip title={t("sets.generationLater")}><span><Button type="primary" disabled>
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
        description={status.operation.error || (status.operation.is_mock ? t("sets.planningMock") : undefined)} />}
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
          <Flex vertical gap="small" style={{ marginTop: 12 }}>
            {PLAN_FIELDS.map((field) => <Flex key={field} gap="small" align="center" wrap>
              <Typography.Text type="secondary">{t(`sets.${field}`)}</Typography.Text>
              <Tag>{t(plan.fields[field].user_locked ? "sets.manualPreserved" : "sets.aiMayUpdate")}</Tag>
              {plan.fields[field].user_locked && <Button size="small" disabled={disabled}
                aria-label={t("sets.releaseFieldLabel", { kind: t(`sets.kind.${plan.kind}`), number: plan.number, field: t(`sets.${field}`) })}
                onClick={() => onChange(plan, field, plan[field], true)}>{t("sets.releaseField")}</Button>}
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
