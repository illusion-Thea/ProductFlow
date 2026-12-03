import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath, URL } from "node:url";
import { loadConfigFromFile } from "vite";
import { verificationEnvironment } from "./verification.config.mjs";

test("Vite dev and preview reject an unregistered environment before serving", async () => {
  const before = { ...process.env };
  const root = fileURLToPath(new URL(".", import.meta.url));
  try {
    delete process.env.PF_RUNTIME_CONTRACT;
    delete process.env.M101_MANIFEST;
    for (const isPreview of [false, true]) {
      await assert.rejects(
        loadConfigFromFile({ command: "serve", mode: "production", isPreview },
          join(root, "vite.config.ts"), root, "silent"),
        /registered environment launcher/,
      );
    }
  } finally {
    process.env = before;
  }
});

test("managed frontend binds the source/proxy and never receives backend credentials", () => {
  const root = mkdtempSync(join(tmpdir(), "pf-runtime-web-"));
  const before = { ...process.env };
  const cwd = process.cwd();
  mkdirSync(join(root, "web"));
  mkdirSync(join(root, "run"));
  const contract = { id: "task", mock_only: true, role: "web", code_root: root,
    source_sha: "a".repeat(40), ports: { api: 39101, web: 39102 }, run_root: join(root, "run") };
  const file = join(root, "contract.json");
  writeFileSync(file, JSON.stringify(contract));
  try {
    process.chdir(join(root, "web"));
    process.env = { PF_RUNTIME_CONTRACT: file, PF_RUNTIME_ENV: "task", PF_RUNTIME_ROLE: "web",
      PF_RUNTIME_SHA: "a".repeat(40),
      WEB_PORT: "39102", VITE_API_BASE_URL: "", VITE_DEV_PROXY_TARGET: "http://127.0.0.1:39101",
      PF_RUNTIME_WEB_CACHE: join(root, "run/cache") };
    writeFileSync(join(root, "web/.env"), "VITE_DEV_PROXY_TARGET=https://wrong.invalid");
    assert.equal(verificationEnvironment().VITE_DEV_PROXY_TARGET, "http://127.0.0.1:39101");
    for (const [key, bad] of Object.entries({ DATABASE_URL: "private", SESSION_SECRET: "private",
      OPENAI_API_KEY: "private", VITE_UNKNOWN: "unexpected", PF_RUNTIME_ROLE: "api",
      VITE_DEV_PROXY_TARGET: "http://127.0.0.1:39104", WEB_PORT: "39104",
      PF_RUNTIME_WEB_CACHE: join(root, "outside"), M101_MANIFEST: "other" })) {
      const prior = process.env[key];
      process.env[key] = bad;
      assert.throws(() => verificationEnvironment(), undefined, key);
      if (prior === undefined) delete process.env[key];
      else process.env[key] = prior;
    }
  } finally {
    process.chdir(cwd);
    process.env = before;
    rmSync(root, { recursive: true, force: true });
  }
});
