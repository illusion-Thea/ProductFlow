import { Flex, Image, Tag, Typography } from "antd";
import { api } from "../../lib/api";
import { useI18n } from "../../lib/preferences";
import type { ImageSetPlanSection } from "../../lib/types";

export function PlanSources({ id, section }: { id: string; section: ImageSetPlanSection }) {
  const { t } = useI18n();
  return <Flex vertical gap="small">
    {section.sources.map((source, index) => <Flex vertical gap={4} key={index}>
      <div><Tag>{t(`sets.source.${source.kind}`)}</Tag><Typography.Text>{source.explanation}</Typography.Text></div>
      {source.info_fields.length > 0 && <Typography.Text type="secondary">
        {t("sets.planInfoSource", { fields: source.info_fields.map((field) => t(`sets.info.${field}`)).join("、") })}
      </Typography.Text>}
      {source.plan_fields.length > 0 && <Typography.Text type="secondary">
        {t("sets.planFieldSource", { fields: source.plan_fields.map((field) =>
          `${t(`sets.kind.${field.kind}`)} ${field.number} · ${t(`sets.${field.field}`)}`).join("、") })}
      </Typography.Text>}
      {source.asset_ids.length > 0 && <Flex gap="small" wrap>
        {source.asset_ids.map((assetId, index) => <Image key={assetId} width={72}
          src={api.toApiUrl(`/api/image-sets/${id}/assets/${assetId}/preview`)}
          alt={t("sets.evidenceImage", { index: index + 1 })} />)}
      </Flex>}
    </Flex>)}
    {section.unknowns.length > 0 && <Typography.Paragraph type="warning">
      {t("sets.unknownItems", { items: section.unknowns.join("；") })}</Typography.Paragraph>}
  </Flex>;
}
