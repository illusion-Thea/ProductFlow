import { useRef } from "react";
import { theme } from "antd";
import { useI18n } from "../../lib/preferences";
import type { ImageSetOverlayLayout } from "../../lib/types";
import { moveLayout } from "./overlayLayout";

interface Props {
  src: string; width: number; height: number; value: ImageSetOverlayLayout; disabled: boolean;
  onChange: (layout: ImageSetOverlayLayout) => void;
}
export function OverlayPreview({ src, width, height, value, disabled, onChange }: Props) {
  const { t } = useI18n();
  const { token } = theme.useToken();
  const container = useRef<HTMLDivElement>(null);
  const drag = useRef<{ pointer: number; x: number; y: number; left: number; top: number; scale: number } | null>(null);
  return <div ref={container} className="set-overlay-preview" style={{ aspectRatio: `${width}/${height}` }}>
    <img src={src} alt={t("sets.generation.preview")} draggable={false} />
    <button type="button" aria-label={t("sets.layout.move")} disabled={disabled} className="set-overlay-handle"
      style={{ left: `${value.x / width * 100}%`, top: `${value.y / height * 100}%`, width: `${value.box_width / width * 100}%`,
        height: `${value.box_height / height * 100}%`, border: `2px dashed ${token.colorPrimary}` }}
      onPointerDown={(event) => {
        if (event.button !== 0 || !container.current) return;
        event.currentTarget.focus(); event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY, left: value.x, top: value.y,
          scale: width / container.current.getBoundingClientRect().width };
      }} onPointerMove={(event) => {
        const start = drag.current;
        if (disabled || !start || start.pointer !== event.pointerId) return;
        onChange(moveLayout(value, start.left + (event.clientX - start.x) * start.scale,
          start.top + (event.clientY - start.y) * start.scale, width, height));
      }} onPointerUp={() => { drag.current = null; }} onLostPointerCapture={() => { drag.current = null; }}
      onPointerCancel={() => { drag.current = null; }} onKeyDown={(event) => {
        const direction = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
        if (!direction) return;
        event.preventDefault(); const step = event.shiftKey ? 10 : 1;
        onChange(moveLayout(value, value.x + direction[0] * step, value.y + direction[1] * step, width, height));
      }} />
  </div>;
}
