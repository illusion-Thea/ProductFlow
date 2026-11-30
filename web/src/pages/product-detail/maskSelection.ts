import type { MaskRect } from "../../lib/types";

export function selectionRect(start: [number, number], end: [number, number]): MaskRect | null {
  const x = Math.min(start[0], end[0]), y = Math.min(start[1], end[1]);
  const width = Math.abs(start[0] - end[0]), height = Math.abs(start[1] - end[1]);
  return width > 0 && height > 0 ? { x, y, width, height } : null;
}

export function imagePoint(clientX: number, clientY: number, bounds: { left: number; top: number; width: number; height: number }): [number, number] {
  return [Math.max(0, Math.min(1, (clientX - bounds.left) / bounds.width)) * 1000,
    Math.max(0, Math.min(1, (clientY - bounds.top) / bounds.height)) * 1000 * bounds.height / bounds.width];
}
