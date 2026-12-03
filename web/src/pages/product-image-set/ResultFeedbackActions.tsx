import { Button, Flex, Tag, Tooltip } from "antd";
import { useI18n } from "../../lib/preferences";
import type { ImageSetComposite, ImageSetFeedback } from "../../lib/types";

interface Props {
  composite: ImageSetComposite; disabled: boolean; current?: boolean; canSelect?: boolean;
  onFeedback: (composite: ImageSetComposite, value: ImageSetFeedback) => void;
  onCurrent?: (compositeId: string | null) => void; onHistory: (composite: ImageSetComposite) => void;
}
export function ResultFeedbackActions({ composite, disabled, current, canSelect, onFeedback, onCurrent, onHistory }: Props) {
  const { t } = useI18n();
  return <Flex vertical gap="small">
    <Flex gap="small" wrap><Tag color={composite.feedback === "adopted" ? "success" : "default"}>{t(`sets.result.${composite.feedback}`)}</Tag>
      {current && <Tag color="blue">{t("sets.result.current")}</Tag>}</Flex>
    <Flex gap="small" wrap>
      {composite.feedback !== "adopted" && <Button size="small" disabled={disabled} onClick={() => onFeedback(composite, "adopted")}>{t("sets.result.adopt")}</Button>}
      {composite.feedback !== "discarded" && <Button size="small" disabled={disabled} onClick={() => onFeedback(composite, "discarded")}>{t("sets.result.discard")}</Button>}
      {composite.feedback !== "undecided" && <Button size="small" disabled={disabled} onClick={() => onFeedback(composite, "undecided")}>{t("sets.result.reset")}</Button>}
      {onCurrent && <Tooltip title={canSelect ? t("sets.result.selectionHint") : t("sets.result.otherRound")}>
        <Button size="small" disabled={disabled || !canSelect || !current && composite.feedback !== "adopted"}
          onClick={() => onCurrent(current ? null : composite.id)}>{t(current ? "sets.result.clearCurrent" : "sets.result.setCurrent")}</Button>
      </Tooltip>}
      <Button size="small" onClick={() => onHistory(composite)}>{t("sets.result.audit")}</Button>
    </Flex>
  </Flex>;
}
