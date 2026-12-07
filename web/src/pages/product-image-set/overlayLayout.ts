import type { ImageSetOverlayLayout } from "../../lib/types";

export function manualLayout(width: number, height: number): ImageSetOverlayLayout {
  const inset = Math.max(8, Math.round(width * 0.05));
  return { x: inset, y: inset, box_width: width - 2 * inset, box_height: Math.round(height * 0.3),
    font_size: Math.max(8, Math.min(64, Math.round(width / 32))), line_spacing: 8, align: "left",
    text_color: "#202020", background_color: "#FFFFFF", negative_space: "" };
}
export function layoutFits(value: ImageSetOverlayLayout, width: number, height: number): boolean {
  return value.x + value.box_width <= width && value.y + value.box_height <= height;
}
export function moveLayout(value: ImageSetOverlayLayout, x: number, y: number, width: number, height: number): ImageSetOverlayLayout {
  return { ...value, x: Math.max(0, Math.min(Math.max(0, width - value.box_width), Math.round(x))),
    y: Math.max(0, Math.min(Math.max(0, height - value.box_height), Math.round(y))) };
}
