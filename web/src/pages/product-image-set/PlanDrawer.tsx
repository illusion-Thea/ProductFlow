import { Alert, Button, Card, Collapse, Drawer, Flex, Form, Input, Tag, Tooltip, Typography } from "antd";
import { useI18n } from "../../lib/preferences";
import { groupOf, type Draft, type Plan } from "./model";

interface Props { open: boolean; draft: Draft; plans: Plan[]; onChange: (plan: Plan) => void; onClose: () => void }
export function PlanDrawer({ open, draft, plans, onChange, onClose }: Props) {
  const { t } = useI18n();
  return <Drawer open={open} onClose={onClose} size={680} title={t("sets.planTitle")}
    styles={{ wrapper: { maxWidth: "calc(100vw - 48px)" } }}
    footer={<Flex justify="space-between" gap="small"><Button onClick={onClose}>{t("sets.back")}</Button>
      <Tooltip title={t("sets.unavailable")}><span><Button type="primary" disabled>
        {t("sets.confirmGenerate", { count: plans.length })}</Button></span></Tooltip></Flex>}>
    <Flex vertical gap="middle">
      <Alert type="info" showIcon title={t("sets.planNotice")} />
      <Typography.Text>{t("sets.planSummary", { count: plans.length, platform: draft.platform, language: t(`sets.language.${draft.language}`) })}</Typography.Text>
      {plans.map((plan) => <Card key={plan.id} size="small" title={`${t(`sets.kind.${plan.kind}`)} ${plan.number}`}
        extra={<Tag>{draft.sizes[groupOf(plan.kind)].width} × {draft.sizes[groupOf(plan.kind)].height}</Tag>}>
        <Form layout="vertical">
          <Form.Item label={t("sets.purpose")} htmlFor={`plan-purpose-${plan.id}`}>
            <Input id={`plan-purpose-${plan.id}`} value={plan.purpose} onChange={(e) => onChange({ ...plan, purpose: e.target.value })} />
          </Form.Item>
          <Form.Item label={`${t("sets.copy")} · ${t(`sets.language.${draft.language}`)}`} htmlFor={`plan-copy-${plan.id}`}>
            <Input.TextArea id={`plan-copy-${plan.id}`} value={plan.copy} autoSize={{ minRows: 2, maxRows: 6 }}
              placeholder={t("sets.copyPlaceholder")} onChange={(e) => onChange({ ...plan, copy: e.target.value })} />
          </Form.Item>
          <Collapse items={[{ key: "prompt", label: t("sets.prompt"), children:
            <Input.TextArea aria-label={`${t("sets.prompt")} ${t(`sets.kind.${plan.kind}`)} ${plan.number}`} value={plan.prompt}
              autoSize={{ minRows: 4, maxRows: 12 }} placeholder={t("sets.promptPlaceholder")}
              onChange={(e) => onChange({ ...plan, prompt: e.target.value })} />,
          }]} />
        </Form>
      </Card>)}
    </Flex>
  </Drawer>;
}
