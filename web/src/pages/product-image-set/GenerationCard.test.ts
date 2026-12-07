import { createElement, type ComponentProps } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryObserver } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { translate, type TranslationKey } from "../../lib/i18n";
import type { ImageSetExports } from "../../lib/imageSetExportTypes";
import type { ImageSetImageOperation } from "../../lib/types";
import { GenerationCard } from "./GenerationCard";

const { buttons } = vi.hoisted(() => ({ buttons: [] as ComponentProps<typeof import("antd").Button>[] }));
vi.mock("antd", async (importOriginal) => {
  const original = await importOriginal<typeof import("antd")>();
  return { ...original, Button: (props: ComponentProps<typeof original.Button>) => {
    buttons.push(props);
    return createElement(original.Button, props);
  } };
});
vi.mock("../../lib/preferences", () => ({
  useI18n: () => ({ t: (key: TranslationKey) => translate("zh-CN", key) }),
}));

const receivedFailure: ImageSetImageOperation = {
  id: "operation", row_version: 2, state: "failed", kind: "image", phase: "failed", wait_closed: false,
  error: "供应商已返回响应，但图片解析、下载或校验失败，可能已计费；不会自动重试。请凭请求编号核对结果。",
  is_mock: false, model: "fixture-model", request_id: "provider-receipt", cost_state: "unconfirmed", cost_actual: null, usage: null,
};
const queryClient = new QueryClient();
const exportState: ComponentProps<typeof GenerationCard>["exports"] = {
  options: [], selected: [], tab: "copy", busy: false, notice: {}, downloading: false, preparing: [],
  query: new QueryObserver<ImageSetExports>(queryClient, { queryKey: ["unused-exports"], enabled: false }).getCurrentResult(),
  preview: "original", previewFile: null, select: vi.fn(), setTab: vi.fn(), openFor: vi.fn(), showPreview: vi.fn(),
  retry: vi.fn(), download: vi.fn(), downloadOriginal: vi.fn(),
};
function render(operation = receivedFailure, overrides: Partial<ComponentProps<typeof GenerationCard>> = {}) {
  buttons.length = 0;
  const onAction = vi.fn();
  const html = renderToStaticMarkup(createElement(GenerationCard, {
    item: { id: "position", item_id: "item", kind: "selling", number: 1, width: 800, height: 800,
      purpose: "", copy: "", prompt: "", layout: null, operation, composite: null, current_composite: null, selection_version: 0 },
    loading: false, loadError: false, disabled: false, cancelled: false, exports: exportState,
    onAction, onSelect: vi.fn(), onHistory: vi.fn(), onEdit: vi.fn(), onRevise: vi.fn(), onFeedback: vi.fn(),
    onCurrent: vi.fn(), onAudit: vi.fn(), onExport: vi.fn(), ...overrides,
  }));
  return { html, onAction };
}
function button(key: TranslationKey) {
  return buttons.find((props) => props.children === translate("zh-CN", key));
}

describe("generation failure actions", () => {
  it("renders the backend receipt warning verbatim and offers explicit retry without closing a nonexistent wait", () => {
    const { html, onAction } = render();
    expect(html).toContain(receivedFailure.error);
    expect(html).toContain("可能已计费");
    expect(button("sets.generation.closeWait")).toBeUndefined();
    expect(button("sets.generation.cancelItem")).toBeUndefined();
    const retry = button("sets.generation.retry");
    expect(retry?.disabled).toBe(false);
    expect(onAction).not.toHaveBeenCalled();
    expect(retry?.onClick).toBeTypeOf("function");
    Reflect.apply(retry!.onClick!, undefined, []);
    expect(onAction).toHaveBeenCalledExactlyOnceWith(receivedFailure, "retry");
  });
  it.each([false, true])("only retries an unknown request after wait_closed=%s", (closed) => {
    const operation = { ...receivedFailure, state: "unknown", wait_closed: closed };
    const { onAction } = render(operation);
    const visible = button(closed ? "sets.generation.retry" : "sets.generation.closeWait");
    expect(visible?.disabled).toBe(false);
    expect(button(closed ? "sets.generation.closeWait" : "sets.generation.retry")).toBeUndefined();
    Reflect.apply(visible!.onClick!, undefined, []);
    expect(onAction).toHaveBeenCalledExactlyOnceWith(operation, closed ? "retry" : "close-wait");
  });
  it("disables retry while a mutation or uncertain write is pending and hides it for cancelled rounds", () => {
    render(receivedFailure, { disabled: true });
    expect(button("sets.generation.retry")?.disabled).toBe(true);
    render(receivedFailure, { cancelled: true });
    expect(button("sets.generation.retry")).toBeUndefined();
    expect(button("sets.generation.closeWait")).toBeUndefined();
  });
});
