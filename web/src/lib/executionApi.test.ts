import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { executionIntent } from "./executionIntent";

const environment = "m101-test-browser";
const draft = { sku: "ONE", source_asset_ids: ["asset"], content_language: "zh-CN" as const,
  output_spec: { width: 32, height: 32, test_only: true as const } };
function response(body: unknown, status = 200) { return new Response(JSON.stringify(body), { status }); }

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv("VITE_VERIFICATION_ENVIRONMENT_ID", environment);
  const records = new Map<string, string>();
  vi.stubGlobal("sessionStorage", { getItem: (key: string) => records.get(key) ?? null,
    setItem: (key: string, value: string) => { records.set(key, value); }, removeItem: (key: string) => { records.delete(key); } });
});
afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

describe("controlled API submission", () => {
  it.each(["prototype", "composition"])("discovers a retained %s create intent without catalog access and replays only its original key", async (kind) => {
    const scope = kind === "prototype" ? "product:product:create-prototype" : "composition:item:create";
    const path = kind === "prototype" ? "/api/products/product/prototype-tasks" : "/api/prototype-tasks/task/items/item/composition-drafts";
    const key = `productflow.execution:${environment}:${scope}`;
    const original = { sku: "original-A", expected_row_version: 3, template_version_id: "frozen-template" };
    const intent = await executionIntent(sessionStorage, key, original);
    const fetcher = vi.fn(async (url: string) => {
      if (url.endsWith("verification-context")) return response({ environment_id: environment, stub_only: true });
      if (url.includes("execution-requests")) return response({ status: "not_found" });
      if (url === path) return response({ id: "accepted-original" }, 201);
      throw new Error("catalog and unrelated requests must not run");
    });
    vi.stubGlobal("fetch", fetcher);
    const { api, PendingSubmissionError } = await import("./api");
    const discover = () => kind === "prototype" ? api.getPrototypeCreationRecovery("product") : api.getCompositionCreationRecovery("task", "item");
    const recovery = discover();
    expect(fetcher).not.toHaveBeenCalled();
    if (!(recovery instanceof PendingSubmissionError)) throw new Error("original recovery missing");
    expect(recovery.originalPayload).toEqual(original);
    expect(await recovery.resume()).toEqual({ id: "accepted-original" });
    const writes = fetcher.mock.calls.filter(([url]) => url === path);
    expect(writes).toHaveLength(1);
    const init = (fetcher.mock.calls as unknown as [string, RequestInit][]).find(([url]) => url === path)![1];
    expect(JSON.parse(String(init.body))).toEqual(original);
    expect(new Headers(init.headers).get("Idempotency-Key")).toBe(intent.key);
    expect(discover()).toBeNull();
    await expect(recovery.resume()).rejects.toThrow("submission_already_resolved");
    expect(fetcher.mock.calls.filter(([url]) => url === path)).toHaveLength(1);
  });
  it.each(["prototype", "composition"])("discovers and resolves a digest-only %s create intent without a new business write", async (kind) => {
    const scope = kind === "prototype" ? "product:product:create-prototype" : "composition:item:create";
    const key = `productflow.execution:${environment}:${scope}`;
    const intent = await executionIntent(sessionStorage, key, { original: "A" });
    sessionStorage.setItem(key, JSON.stringify({ key: intent.key, payloadHash: intent.payloadHash }));
    const fetcher = vi.fn(async (url: string) => {
      if (url.endsWith("verification-context")) return response({ environment_id: environment, stub_only: true });
      if (url === `/api/execution-requests/${intent.key}/resolve`) return response({ status: "closed" });
      throw new Error("must not access templates or submit business work");
    });
    vi.stubGlobal("fetch", fetcher);
    const { api, MissingSubmissionPayloadError } = await import("./api");
    const recovery = kind === "prototype" ? api.getPrototypeCreationRecovery("product") : api.getCompositionCreationRecovery("task", "item");
    expect(fetcher).not.toHaveBeenCalled();
    if (!(recovery instanceof MissingSubmissionPayloadError)) throw new Error("digest recovery missing");
    expect(await recovery.resolve()).toEqual({ status: "closed" });
    expect(sessionStorage.getItem(key)).toBeNull();
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it("keeps missing or malformed retained records read-only and does not crash the form", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    const { api, ApiError } = await import("./api");
    expect(api.getPrototypeCreationRecovery("product")).toBeNull();
    expect(sessionStorage.getItem(key)).toBeNull();
    sessionStorage.setItem(key, "{invalid-record");
    expect(api.getPrototypeCreationRecovery("product")).toBeInstanceOf(ApiError);
    expect(sessionStorage.getItem(key)).toBe("{invalid-record");
    expect(fetcher).not.toHaveBeenCalled();
  });
  it("retains JSON Content-Type, credentials and the explicit idempotency header together", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(response({ environment_id: environment, stub_only: true }))
      .mockResolvedValueOnce(response({ id: "accepted" }, 201));
    vi.stubGlobal("fetch", fetcher);
    const { api } = await import("./api");
    await api.createPrototype("product", "experiment", draft);
    const init = fetcher.mock.calls[1][1] as RequestInit;
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(new Headers(init.headers).get("Idempotency-Key")).toMatch(/^[a-f0-9-]{36}$/);
    expect(init.credentials).toBe("include");
    expect(JSON.parse(String(init.body))).toEqual({ ...draft, experiment_run_id: "experiment" });
  });
  it("reconciles an uncertain committed request without a second write", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(response({ environment_id: environment, stub_only: true }))
      .mockRejectedValueOnce(new TypeError("fixture response lost"))
      .mockResolvedValueOnce(response({ status: "committed", response: { id: "original" } }));
    vi.stubGlobal("fetch", fetcher);
    const { api } = await import("./api");
    expect(await api.createPrototype("product", "experiment", draft)).toEqual({ id: "original" });
    expect(fetcher.mock.calls.filter(([, init]) => init.method === "POST")).toHaveLength(1);
  });
  it("recovering an earlier committed payload must not report success saving newer edits", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    await executionIntent(sessionStorage, key, { ...draft, experiment_run_id: "experiment" });
    const fetcher = vi.fn().mockResolvedValueOnce(response({ environment_id: environment, stub_only: true }))
      .mockResolvedValueOnce(response({ status: "committed", response: { id: "original" } }));
    vi.stubGlobal("fetch", fetcher);
    const { api } = await import("./api");
    let currentDraft: string | null = "changed locally";
    const error = await api.createPrototype("product", "experiment", { ...draft, sku: currentDraft }).then(() => {
      currentDraft = null;
    }).catch((value: unknown) => value);
    expect(error).toBeInstanceOf(Error);
    expect((error as Error).message).toContain("previous_submission_recovered");
    expect(error).toHaveProperty("result", { id: "original" });
    expect(currentDraft).toBe("changed locally");
    expect(fetcher.mock.calls.every(([, init]) => init.method !== "POST")).toBe(true);
    expect(sessionStorage.getItem(key)).toBeNull();
  });
  it("lookup miss never releases an unresolved different intent", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    const intent = await executionIntent(sessionStorage, key, { ...draft, experiment_run_id: "experiment" });
    const fetcher = vi.fn().mockResolvedValueOnce(response({ environment_id: environment, stub_only: true }))
      .mockResolvedValueOnce(response({ status: "not_found" }));
    vi.stubGlobal("fetch", fetcher);
    const { api } = await import("./api");
    await expect(api.createPrototype("product", "experiment", { ...draft, sku: "new" })).rejects.toThrow("submission_unresolved");
    expect(JSON.parse(sessionStorage.getItem(key)!).key).toBe(intent.key);
    expect(fetcher.mock.calls).toHaveLength(2);
  });
  it("can explicitly replay the original payload after reload while retaining newer edits", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    const original = { ...draft, experiment_run_id: "experiment" };
    const intent = await executionIntent(sessionStorage, key, original);
    const fetcher = vi.fn()
      .mockResolvedValueOnce(response({ environment_id: environment, stub_only: true }))
      .mockResolvedValueOnce(response({ status: "not_found" }))
      .mockResolvedValueOnce(response({ environment_id: environment, stub_only: true }))
      .mockResolvedValueOnce(response({ status: "not_found" }))
      .mockResolvedValueOnce(response({ id: "accepted-original" }, 201));
    vi.stubGlobal("fetch", fetcher);
    const { api } = await import("./api");
    const error = await api.createPrototype("product", "experiment", { ...draft, sku: "newer" }).catch((value: unknown) => value);
    expect(error).toHaveProperty("resume", expect.any(Function));
    if (!(error instanceof Error) || !("resume" in error) || typeof error.resume !== "function") throw error;
    await error.resume();
    const writes = fetcher.mock.calls.filter(([, init]) => init.method === "POST");
    expect(writes).toHaveLength(1);
    expect(JSON.parse(String(writes[0][1].body))).toEqual(original);
    expect(new Headers(writes[0][1].headers).get("Idempotency-Key")).toBe(intent.key);
    expect(sessionStorage.getItem(key)).toBeNull();
  });
  it("an already used recovery button cannot create a replacement submission", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    await executionIntent(sessionStorage, key, { ...draft, experiment_run_id: "experiment" });
    const fetcher = vi.fn(async (path: string, init: RequestInit) => {
      if (path.endsWith("verification-context")) return response({ environment_id: environment, stub_only: true });
      if (path.includes("execution-requests")) return response({ status: "not_found" });
      expect(init.method).toBe("POST");
      return response({ id: "accepted-original" }, 201);
    });
    vi.stubGlobal("fetch", fetcher);
    const { api, PendingSubmissionError } = await import("./api");
    const error = await api.createPrototype("product", "experiment", { ...draft, sku: "newer" }).catch((value: unknown) => value);
    if (!(error instanceof PendingSubmissionError)) throw error;
    await error.resume();
    await expect(error.resume()).rejects.toThrow("submission_already_resolved");
    expect(fetcher.mock.calls.filter(([, init]) => init.method === "POST")).toHaveLength(1);
    expect(sessionStorage.getItem(key)).toBeNull();
  });
  it("explicitly resolves a digest-only intent without submitting the newer draft", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    const intent = await executionIntent(sessionStorage, key, { ...draft, experiment_run_id: "experiment" });
    sessionStorage.setItem(key, JSON.stringify({ key: intent.key, payloadHash: intent.payloadHash }));
    const fetcher = vi.fn(async (path: string) => {
      if (path.endsWith("verification-context")) return response({ environment_id: environment, stub_only: true });
      if (path.endsWith("/resolve")) return response({ status: "closed" });
      if (path.includes("execution-requests")) return response({ status: "not_found" });
      throw new Error("must not create a business submission");
    });
    vi.stubGlobal("fetch", fetcher);
    const { api } = await import("./api");
    const error = await api.createPrototype("product", "experiment", { ...draft, sku: "newer" }).catch((value: unknown) => value);
    expect(error).toHaveProperty("resolve", expect.any(Function));
    if (!(error instanceof Error) || !("resolve" in error) || typeof error.resolve !== "function") throw error;
    expect(sessionStorage.getItem(key)).not.toBeNull();
    expect(await error.resolve()).toEqual({ status: "closed" });
    expect(sessionStorage.getItem(key)).toBeNull();
    await expect(error.resolve()).rejects.toThrow("submission_already_resolved");
    const writes = fetcher.mock.calls.filter((call) => String(call[0]).endsWith("/resolve"));
    expect(writes).toHaveLength(1);
    expect(String(writes[0][0])).toContain(intent.key);
  });
  it.each(["network", "server", "not_found", "malformed"])("retains the old digest/key when resolution is uncertain: %s", async (failure) => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    const intent = await executionIntent(sessionStorage, key, { ...draft, experiment_run_id: "experiment" });
    const old = JSON.stringify({ key: intent.key, payloadHash: intent.payloadHash });
    sessionStorage.setItem(key, old);
    vi.stubGlobal("fetch", vi.fn(async (path: string) => {
      if (path.endsWith("verification-context")) return response({ environment_id: environment, stub_only: true });
      if (path.endsWith("/resolve")) {
        if (failure === "network") throw new TypeError("synthetic response loss");
        if (failure === "malformed") return response({ status: "committed" });
        return failure === "server" ? response({ detail: "commit_result_unknown" }, 503) : response({ status: "not_found" });
      }
      return response({ status: "not_found" });
    }));
    const { api, MissingSubmissionPayloadError } = await import("./api");
    const error = await api.createPrototype("product", "experiment", { ...draft, sku: "newer" }).catch((value: unknown) => value);
    if (!(error instanceof MissingSubmissionPayloadError)) throw error;
    await expect(error.resolve()).rejects.toThrow();
    expect(sessionStorage.getItem(key)).toBe(old);
  });
  it("an old resolution callback cannot clear a replacement intent", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    const intent = await executionIntent(sessionStorage, key, { ...draft, experiment_run_id: "experiment" });
    sessionStorage.setItem(key, JSON.stringify({ key: intent.key, payloadHash: intent.payloadHash }));
    const fetcher = vi.fn(async (path: string) => path.endsWith("verification-context")
      ? response({ environment_id: environment, stub_only: true }) : response({ status: "not_found" }));
    vi.stubGlobal("fetch", fetcher);
    const { api, MissingSubmissionPayloadError } = await import("./api");
    const error = await api.createPrototype("product", "experiment", { ...draft, sku: "newer" }).catch((value: unknown) => value);
    if (!(error instanceof MissingSubmissionPayloadError)) throw error;
    const replacement = JSON.stringify({ ...intent, key: crypto.randomUUID() });
    sessionStorage.setItem(key, replacement);
    await expect(error.resolve()).rejects.toThrow("submission_already_resolved");
    expect(sessionStorage.getItem(key)).toBe(replacement);
    expect(fetcher.mock.calls.some(([path]) => path.endsWith("/resolve"))).toBe(false);
  });
  it("reconciles a lost closure receipt without automatically submitting the new draft", async () => {
    const key = `productflow.execution:${environment}:product:product:create-prototype`;
    await executionIntent(sessionStorage, key, { ...draft, experiment_run_id: "experiment" });
    const fetcher = vi.fn(async (path: string) => path.endsWith("verification-context")
      ? response({ environment_id: environment, stub_only: true }) : response({ status: "closed" }));
    vi.stubGlobal("fetch", fetcher);
    const { api } = await import("./api");
    await expect(api.createPrototype("product", "experiment", { ...draft, sku: "newer" })).rejects.toThrow("submission_closed");
    expect(fetcher.mock.calls).toHaveLength(2);
    expect(sessionStorage.getItem(key)).toBeNull();
  });
});
