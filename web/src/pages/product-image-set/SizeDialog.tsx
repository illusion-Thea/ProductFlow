import { useState } from "react";
import { Alert, Flex, Form, Input, Modal, Segmented, Switch, Typography } from "antd";
import { useI18n } from "../../lib/preferences";
import { DEFAULT_IMAGE_GENERATION_MAX_DIMENSION, IMAGE_GENERATION_MIN_DIMENSION,
  IMAGE_GENERATION_DIMENSION_MULTIPLE } from "../../lib/imageSizes";
import { linkedDimension, RATIOS, validSize, type Group, type Size } from "./model";

interface Props { group: Group; value: Size; disabled?: boolean; maxDimension?: number; onSave: (size: Size) => void; onClose: () => void }

// Mounted only while open: Cancel discards the modal draft without changing the group.
export function SizeDialog({ group, value, onSave, onClose, disabled = false, maxDimension = DEFAULT_IMAGE_GENERATION_MAX_DIMENSION }: Props) {
  const { t } = useI18n();
  const [width, setWidth] = useState(String(value.width));
  const [height, setHeight] = useState(String(value.height));
  const [ratio, setRatio] = useState(value.ratio);
  const [locked, setLocked] = useState(value.locked);
  const [lockRatio, setLockRatio] = useState([value.width, value.height]);
  const valid = validSize(width, height, maxDimension);

  function selectRatio(next: Size["ratio"]) {
    setRatio(next);
    if (next === "custom") return;
    const [w, h] = next.split(":").map(Number);
    // Exact preset dimensions; custom input is never silently calibrated.
    const multiplier = next === "1:1" ? 2048 : next === "2:3" || next === "3:2" ? 1024 : 512;
    setWidth(String(w * multiplier)); setHeight(String(h * multiplier));
    setLockRatio([w, h]); setLocked(true);
  }
  function change(axis: "width" | "height", next: string) {
    if (axis === "width") {
      setWidth(next);
      if (locked) setHeight(linkedDimension(next, lockRatio[1], lockRatio[0]));
    } else {
      setHeight(next);
      if (locked) setWidth(linkedDimension(next, lockRatio[0], lockRatio[1]));
    }
    if (!locked) setRatio("custom");
  }
  return <Modal open title={t("sets.groupDimensions", { group: t(`sets.${group}`) })}
    onCancel={onClose} okText={t("sets.done")} cancelText={t("sets.cancel")}
    okButtonProps={{ disabled: disabled || !valid }} onOk={() => !disabled && valid && onSave({ width: Number(width), height: Number(height), ratio, locked })}>
    <Flex vertical gap="large">
      <Segmented block disabled={disabled} value={ratio} onChange={selectRatio}
        options={RATIOS.map((r) => ({ value: r, label: r === "custom" ? t("sets.custom") : r }))} />
      <Form layout="vertical" disabled={disabled}>
        <Flex gap="middle">
          <Form.Item label={t("sets.width")} htmlFor="set-size-width" style={{ flex: 1 }}>
            <Input id="set-size-width" inputMode="numeric" value={width} status={valid ? undefined : "error"}
              onChange={(e) => change("width", e.target.value)} />
          </Form.Item>
          <Form.Item label={t("sets.height")} htmlFor="set-size-height" style={{ flex: 1 }}>
            <Input id="set-size-height" inputMode="numeric" value={height} status={valid ? undefined : "error"}
              onChange={(e) => change("height", e.target.value)} />
          </Form.Item>
        </Flex>
        <Flex align="center" gap="small">
          <Switch checked={locked} aria-label={t("sets.lock")} disabled={disabled || (!valid && !locked)}
            onChange={(checked) => { setLocked(checked); if (checked) setLockRatio([Number(width), Number(height)]); }} />
          <Typography.Text>{t("sets.lock")}</Typography.Text>
        </Flex>
      </Form>
      {!valid && <Alert showIcon type="error" title={t("sets.invalidSize")} role="alert" />}
      <Typography.Text type="secondary">{t("sets.sizeHint", {
        min: IMAGE_GENERATION_MIN_DIMENSION, max: maxDimension,
        multiple: IMAGE_GENERATION_DIMENSION_MULTIPLE,
      })}</Typography.Text>
    </Flex>
  </Modal>;
}
