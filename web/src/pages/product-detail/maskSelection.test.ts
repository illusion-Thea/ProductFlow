import { describe, expect, it } from "vitest";
import { imagePoint, selectionRect } from "./maskSelection";

describe("mask selection", () => {
  it("maps scaled desktop preview to stable preview coordinates", () => {
    expect(imagePoint(70, 100, { left: 20, top: 50, width: 200, height: 400 })).toEqual([250, 250]);
    expect(imagePoint(700, -10, { left: 20, top: 50, width: 200, height: 400 })).toEqual([1000, 0]);
  });
  it("supports reverse dragging but rejects an empty selection", () => {
    expect(selectionRect([500, 600], [100, 200])).toEqual({ x: 100, y: 200, width: 400, height: 400 });
    expect(selectionRect([10, 20], [10, 30])).toBeNull();
  });
});
