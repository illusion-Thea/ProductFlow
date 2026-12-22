import { createElement, type ComponentProps, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../../lib/api";
import type { ImageSetSlotDraft, ImageSetWorkflowContext, WorkflowPromptVersion } from "../../../lib/imageSetWorkflowTypes";
import { translate, type TranslationKey } from "../../../lib/i18n";
import { SlotWorkflowPanel } from "./SlotWorkflowPanel";
import { ReferenceWorkflowWorkspace, type ReferenceWorkflowWorkspaceProps } from "./ReferenceWorkflowWorkspace";
import { useSlotWorkflow } from "./useSlotWorkflow";
import { draftInput } from "./workflowState";
import { useSlotGeneration } from "./useSlotGeneration";
import { GenerateStep } from "./GenerateStep";
import type { ImageSetGeneration, ImageSetImageOperation } from "../../../lib/imageSetGenerationTypes";
import type { ReferenceGenerationPreflight } from "../../../lib/imageSetReferenceGeneration";

type StepsProps = ComponentProps<typeof import("antd").Steps>;
type StageProps = ComponentProps<typeof import("../ImageWorkbench").ImageStage>;
type TileProps = ComponentProps<typeof import("../ImageWorkbench").SlotTile>;
type WorkbenchProps = ComponentProps<typeof import("../ImageWorkbench").ImageWorkbench>;
type ButtonProps = ComponentProps<typeof import("antd").Button>;
const captured = vi.hoisted(() => ({ steps: [] as NonNullable<StepsProps["items"]>,
  stage: null as StageProps | null, thumbnails: [] as (string | undefined)[], buttons: [] as ButtonProps[],
  confirm: vi.fn<(props: { content?: ReactNode }) => Promise<boolean>>() }));

vi.mock("./useSlotWorkflow", () => ({ useSlotWorkflow: vi.fn() }));
vi.mock("./useSlotGeneration", () => ({ useSlotGeneration: vi.fn() }));
vi.mock("../../../lib/preferences", () => ({
  useI18n: () => ({ t: (key: TranslationKey) => translate("zh-CN", key) }),
}));
vi.mock("antd", async (importOriginal) => {
  const original = await importOriginal<typeof import("antd")>();
  return { ...original, Modal: { ...original.Modal, useModal: () => [{ confirm: captured.confirm }, null] },
    Button: (props: ButtonProps) => { captured.buttons.push(props); return createElement(original.Button, props); },
    Steps: (props: StepsProps) => {
    captured.steps = props.items ?? [];
    return createElement(original.Steps, props);
  } };
});
vi.mock("../ImageWorkbench", () => ({
  ImageWorkbench: (props: WorkbenchProps) => createElement("section", null,
    props.toolbar, props.notices, props.stage, props.slots(() => undefined), props.editor),
  ImageStage: (props: StageProps) => { captured.stage = props; return createElement("img", { src: props.src }); },
  SlotTile: (props: TileProps) => { captured.thumbnails.push(props.image); return null; },
}));

const context: ImageSetWorkflowContext = { id: "old-context", set_id: "root", environment: "a".repeat(64),
  input_sha256: "b".repeat(64), created_at: "2026-12-11T00:00:00Z", snapshot: {
    schema_version: 1, workflow_mode: "reference_guided", language: "zh", source_draft_revision: 1,
    source_root_version: 1, product_assets: [{ asset_id: "original-asset", sha256: "c".repeat(64) }],
    product_info_text: "原商品", user_supplementary_input: "", platform: "Shopee", market: "MY",
    items: Array.from({ length: 10 }, (_, i) => ({ item_id: `slot-${i}`, kind: "selling", number: i + 1, width: 800, height: 800 })),
  } };
const server: ImageSetSlotDraft = { environment: context.environment, set_id: context.set_id, context_id: context.id,
  item_id: "slot-0", id: "draft", row_version: 3, reference_asset_id: null, copy: "旧文字", visual_prompt: "旧构图",
  input_sha256: "d".repeat(64), selected_prompt_version_id: null, confirmed_prompt_version_id: null };
const history: WorkflowPromptVersion = { ...server, id: "historic-plan", slot_draft_id: server.id,
  revision_draft_id: null, source: "manual", source_prompt_version_id: null, reference_asset_id: "removed-target",
  rules_version: "manual_draft_v1", rules_sha256: "e".repeat(64), operation_id: null, attempt_id: null,
  document: { language: "zh", copy: server.copy, visual_prompt: server.visual_prompt },
  applicable: false, created_at: context.created_at };

function slotState(): ReturnType<typeof useSlotWorkflow> {
  return { server, input: draftInput(server), reference: undefined, conflict: false, pending: { rows: [], error: "", blocked: false },
    busy: false, history: [history], historyLoading: false, historyError: null, moreHistory: false,
    loadMoreHistory: vi.fn(), refreshHistory: vi.fn(), recoveredUpload: null, useUploaded: vi.fn(), error: "", notice: "",
    loading: false, refresh: vi.fn(), change: vi.fn(), save: vi.fn(), useServer: vi.fn(), keepLocal: vi.fn(), upload: vi.fn(),
    analyze: vi.fn(), selectCandidate: vi.fn(), confirm: vi.fn(), action: vi.fn(), resolve: vi.fn() };
}
function imageState(): ReturnType<typeof useSlotGeneration> {
  return { selected: [], pending: { rows: [], error: "", blocked: false }, error: "", busy: false,
    select: vi.fn(), prepare: vi.fn(), confirm: vi.fn(), action: vi.fn(), resolve: vi.fn() };
}
function renderPanel(disabled: boolean, round?: ImageSetGeneration) {
  return renderToStaticMarkup(createElement(SlotWorkflowPanel, {
    context, itemId: server.item_id, title: "卖点图 1", index: 0, count: 10, disabled, round,
    onPrevious: vi.fn(), onNext: vi.fn(), acceptGeneration: vi.fn(), refreshGeneration: vi.fn(), generationLoading: false,
  }));
}
function workspaceProps(): ReferenceWorkflowWorkspaceProps {
  return { shared: { id: context.set_id, revision: 2, initialSlots: context.snapshot.items,
    initialImage: "/current-product.png", dirty: false, blocked: false },
  preparation: { busy: false, blocked: false, run: vi.fn(), saveSharedInputs: vi.fn() },
  contexts: { rows: [context], loaded: true, loading: false, error: null, hasMore: false, loadMore: vi.fn(), refresh: vi.fn() },
  enabled: true, onLegacy: vi.fn() };
}
function renderWorkspace(props: ReferenceWorkflowWorkspaceProps) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const html = renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(ReferenceWorkflowWorkspace, props)));
  client.clear();
  return html;
}
beforeEach(() => {
  captured.steps = []; captured.stage = null; captured.thumbnails = []; captured.buttons = [];
  captured.confirm.mockReset(); captured.confirm.mockResolvedValue(true);
  vi.stubGlobal("sessionStorage", { getItem: () => null, setItem: vi.fn() });
  vi.mocked(useSlotWorkflow).mockReturnValue(slotState());
  vi.mocked(useSlotGeneration).mockReturnValue(imageState());
});

describe("image operation access and risk acknowledgement", () => {
  it.each(["queued", "unknown", "awaiting_local_decision", "cancelled"])("keeps %s management reachable after draft changes", (status) => {
    const operation: ImageSetImageOperation = { id: "operation", row_version: 1, state: status, kind: "image", phase: "model_image",
      wait_closed: false, error: null, is_mock: true, model: "mock", request_id: null, cost_state: null, cost_actual: null, usage: null };
    const round: ImageSetGeneration = { id: "round", image_set_id: context.set_id, context_id: context.id, workflow_mode: "reference_guided",
      plan_version_id: null, language: "zh", created_at: context.created_at, state: "active", row_version: 1, status_version: 1,
      cancel_requested: false, kind: "whole", source_composite_id: null, items: [{ id: "position", item_id: server.item_id,
        kind: "selling", number: 1, width: 800, height: 800, purpose: "selling-1", copy: "", prompt: "原方案", layout: null,
        operation, composite: null, current_composite: null, selection_version: 0 }] };
    for (const disabled of [false, true]) for (const reference of [null, "target"]) {
      const state = slotState();
      state.server = { ...server, reference_asset_id: reference, copy: "改后的文字" };
      state.input = draftInput(state.server);
      vi.mocked(useSlotWorkflow).mockReturnValue(state);
      renderPanel(disabled, round);
      expect(captured.steps[2].disabled).toBe(false);
      expect(captured.steps[2].status).toBe("wait");
      expect(state.confirm).not.toHaveBeenCalled();
      const action = vi.fn(); captured.buttons = [];
      renderToStaticMarkup(createElement(GenerateStep, { context, selected: [], onSelect: vi.fn(), disabled,
        actionDisabled: false, operation, round, action }));
      expect(captured.buttons.length).toBeGreaterThan(0);
      if (status === "cancelled") {
        expect(captured.buttons[0].children).toBe("按原方案重新生成");
        expect(Boolean(captured.buttons[0].disabled)).toBe(disabled);
        captured.buttons = [];
        renderToStaticMarkup(createElement(GenerateStep, { context, selected: [], onSelect: vi.fn(), disabled,
          actionDisabled: false, operation: { ...operation, cost_state: "unconfirmed" }, round, action }));
        expect(captured.buttons).toHaveLength(0);
      } else {
        expect(captured.buttons.every((button) => !button.disabled)).toBe(true);
      }
      expect(state.server.confirmed_prompt_version_id).toBeNull();
    }
  });
  it.each([[true, true], [true, false], [false, true]])("uses preflight risk=%s with explicit confirmation=%s before a round exists", async (risk, accepted) => {
    const state = slotState();
    state.server = { ...server, reference_asset_id: "target", selected_prompt_version_id: "version", confirmed_prompt_version_id: "version" };
    state.input = draftInput(state.server);
    const image = imageState();
    const preview: ReferenceGenerationPreflight = { environment: context.environment, set_id: context.set_id, context_id: context.id,
      item_id: server.item_id, draft_id: server.id, draft_row_version: 3, prompt_version_id: "version", input_sha256: "f".repeat(64),
      compiled_prompt: "商品原图", copy: "", language: "zh", compiler_version: "reference_rebuild_v1", width: 800, height: 800,
      model: "mock", is_mock: true, image_count: 1, image_total_bytes: 120, has_uncertain_request: risk, images: [] };
    vi.mocked(image.prepare).mockResolvedValue(preview);
    vi.mocked(useSlotGeneration).mockReturnValue(image);
    vi.mocked(useSlotWorkflow).mockReturnValue(state);
    captured.confirm.mockResolvedValue(accepted);
    renderPanel(false);
    const button = captured.buttons.find((row) => row.type === "primary");
    expect(button?.disabled).toBe(false);
    button?.onClick?.({} as Parameters<NonNullable<ButtonProps["onClick"]>>[0]);
    await vi.waitFor(() => expect(captured.confirm).toHaveBeenCalledOnce());
    const content = renderToStaticMarkup(createElement("div", null, captured.confirm.mock.calls[0][0].content));
    expect(content.includes("重复计费")).toBe(risk);
    if (accepted) expect(image.confirm).toHaveBeenCalledWith(state.server, preview, risk);
    else expect(image.confirm).not.toHaveBeenCalled();
  });
});

describe("historical workflow reading", () => {
  it.each([false, true])("keeps history reachable without a target, read-only=%s, without any write", (disabled) => {
    const state = slotState();
    vi.mocked(useSlotWorkflow).mockReturnValue(state);
    const cache = new QueryClient();
    renderToStaticMarkup(createElement(QueryClientProvider, { client: cache }, createElement(SlotWorkflowPanel, {
      context, itemId: server.item_id, title: "卖点图 1", index: 0, count: 10, disabled, onPrevious: vi.fn(), onNext: vi.fn(),
      acceptGeneration: vi.fn(), refreshGeneration: vi.fn(), generationLoading: false,
    })));
    cache.clear();
    expect(captured.steps[1].disabled).toBe(false);
    expect(captured.steps[2].disabled).toBe(true);
    for (const action of [state.change, state.save, state.selectCandidate, state.confirm, state.analyze]) expect(action).not.toHaveBeenCalled();
    expect(state.server).toEqual(server);
    expect(state.history).toEqual([history]);
  });
  it.each([true, false])("uses the frozen source in the stage and every thumbnail, feature enabled=%s", (enabled) => {
    const props = workspaceProps(); props.enabled = enabled;
    renderWorkspace(props);
    const expected = api.imageSetAssetPreviewUrl(context.set_id, "original-asset");
    expect(captured.stage?.src).toBe(expected);
    expect(captured.thumbnails).toEqual(Array(10).fill(expected));
    expect(props.preparation.run).not.toHaveBeenCalled();
  });
  it("keeps the frozen source when current product images are empty", () => {
    const props = workspaceProps(); props.shared.initialImage = undefined;
    renderWorkspace(props);
    expect(captured.stage?.src).toBe(api.imageSetAssetPreviewUrl(context.set_id, "original-asset"));
  });
  it.each(["loading", "failed"])("never substitutes current images while the context list is %s", (phase) => {
    const props = workspaceProps(); props.contexts.rows = []; props.contexts.loaded = false;
    props.contexts.error = phase === "failed" ? new Error("offline") : null;
    renderWorkspace(props);
    expect(captured.stage?.src).toBeUndefined();
    expect(captured.thumbnails).toEqual(Array(10).fill(undefined));
  });
  it("never substitutes current images while the selected historical context loads outside the list", () => {
    vi.stubGlobal("sessionStorage", { getItem: (key: string) => key.includes(".context:") ? context.id : null, setItem: vi.fn() });
    const props = workspaceProps(); props.contexts.rows = [];
    renderWorkspace(props);
    expect(captured.stage?.src).toBeUndefined();
  });
  it("uses current images only after a successful empty context list", () => {
    const props = workspaceProps(); props.contexts.rows = [];
    renderWorkspace(props);
    expect(captured.stage?.src).toBe(props.shared.initialImage);
    expect(captured.thumbnails).toEqual(Array(10).fill(props.shared.initialImage));
  });
});
