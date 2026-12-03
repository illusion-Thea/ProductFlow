import { Alert, Flex, Form, Input, InputNumber, Select } from "antd";
import { useI18n } from "../../lib/preferences";
import type { ImageSetOverlayLayout } from "../../lib/types";
import { layoutFits } from "./overlayLayout";

interface Props {
  value: ImageSetOverlayLayout; width: number; height: number; disabled?: boolean; idPrefix: string;
  onChange: (value: ImageSetOverlayLayout) => void; planning?: boolean;
}
export function OverlayLayoutFields({ value, width, height, disabled, idPrefix, onChange, planning }: Props) {
  const { t } = useI18n();
  const numbers = [
    ["x", "x", 0, width], ["y", "y", 0, height], ["box_width", "width", 1, width],
    ["box_height", "height", 1, height], ["font_size", "fontSize", 8, 256], ["line_spacing", "spacing", 0, 128],
  ] as const;
  return <Flex vertical gap="small">
    {!layoutFits(value, width, height) && <Alert type="error" title={t("sets.layout.invalid")} showIcon />}
    <Flex gap="small" wrap>{numbers.map(([field, label, min, max]) => <Form.Item key={field}
      label={t(`sets.layout.${label}`)} htmlFor={`${idPrefix}-${field}`} style={{ marginBottom: 8 }}>
      <InputNumber id={`${idPrefix}-${field}`} value={value[field]} min={min} max={max} precision={0}
        disabled={disabled} style={{ width: 150 }} onChange={(number) => {
          if (typeof number === "number" && Number.isInteger(number)) onChange({ ...value, [field]: number });
        }} />
    </Form.Item>)}</Flex>
    <Flex gap="small" wrap>
      <Form.Item label={t("sets.layout.align")} htmlFor={`${idPrefix}-align`} style={{ marginBottom: 8 }}>
        <Select id={`${idPrefix}-align`} value={value.align} disabled={disabled} style={{ width: 150 }}
          options={(["left", "center", "right"] as const).map((align) => ({ value: align, label: t(`sets.layout.${align}`) }))}
          onChange={(align) => onChange({ ...value, align })} />
      </Form.Item>
      {(["text_color", "background_color"] as const).map((field) => <Form.Item key={field}
        label={t(field === "text_color" ? "sets.layout.color" : "sets.layout.background")}
        htmlFor={`${idPrefix}-${field}`} style={{ marginBottom: 8 }}>
        <Input id={`${idPrefix}-${field}`} type="color" value={value[field]} disabled={disabled}
          style={{ width: 72 }} onChange={(event) => onChange({ ...value, [field]: event.target.value })} />
      </Form.Item>)}
    </Flex>
    {planning && <Form.Item label={t("sets.layout.space")} htmlFor={`${idPrefix}-space`}>
      <Input.TextArea id={`${idPrefix}-space`} value={value.negative_space} disabled={disabled} maxLength={2048}
        autoSize={{ minRows: 2, maxRows: 4 }} onChange={(event) => onChange({ ...value, negative_space: event.target.value })} />
    </Form.Item>}
  </Flex>;
}
