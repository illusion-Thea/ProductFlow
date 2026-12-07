import { existsSync, readFileSync, realpathSync } from "node:fs";
import { dirname, isAbsolute, relative, resolve } from "node:path";
import process from "node:process";

// Kept in a Node module so the browser's type environment has no Node globals.
// No dotenv loading is allowed when an isolated manifest is present.
export function verificationEnvironment() {
  if (process.env.PF_RUNTIME_CONTRACT) {
    if (process.env.M101_MANIFEST) throw new Error("Cannot mix managed and verification environments");
    const env = process.env;
    const contract = JSON.parse(readFileSync(env.PF_RUNTIME_CONTRACT, "utf8"));
    if (!contract.mock_only || contract.role !== "web"
      || env.PF_RUNTIME_ROLE !== "web" || !/^[0-9a-f]{40}$/.test(contract.source_sha)
      || env.PF_RUNTIME_ENV !== contract.id || env.PF_RUNTIME_SHA !== contract.source_sha
      || env.VITE_DEV_PROXY_TARGET !== `http://127.0.0.1:${contract.ports.api}`
      || Number(env.WEB_PORT) !== contract.ports.web || env.VITE_API_BASE_URL
      || ["DATABASE_URL", "REDIS_URL", "ADMIN_ACCESS_KEY", "SETTINGS_ACCESS_TOKEN",
        "SESSION_SECRET", "TEXT_API_KEY", "IMAGE_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY"].some((key) => key in env)
      || Object.keys(env).some((key) => key.startsWith("VITE_")
        && !["VITE_API_BASE_URL", "VITE_DEV_PROXY_TARGET"].includes(key))) {
      throw new Error("Managed web environment identity, proxy or credential mismatch");
    }
    if (realpathSync(process.cwd()) !== realpathSync(resolve(contract.code_root, "web"))) {
      throw new Error("Managed web code root mismatch");
    }
    const cache = relative(realpathSync(contract.run_root), resolve(env.PF_RUNTIME_WEB_CACHE || ""));
    if (!cache || cache.startsWith("..") || isAbsolute(cache)) throw new Error("Unsafe managed web cache");
    return { ...env, M101_WEB_CACHE: env.PF_RUNTIME_WEB_CACHE };
  }
  if (!process.env.M101_MANIFEST) return null;
  const env = process.env;
  const manifest = JSON.parse(readFileSync(env.M101_MANIFEST, "utf8"));
  if (!manifest.stub_only || !manifest.isolation_preflight_passed
    || env.VITE_VERIFICATION_ENVIRONMENT_ID !== manifest.environment_id
    || env.VITE_DEV_PROXY_TARGET !== `http://127.0.0.1:${manifest.ports.api}`
    || Number(env.WEB_PORT) !== manifest.ports.web || env.VITE_API_BASE_URL) {
    throw new Error("Verification proxy/environment mismatch");
  }
  const root = realpathSync(manifest.run_root);
  for (const path of [env.M101_WEB_CACHE, env.M101_WEB_DIST]) {
    if (!path) throw new Error("Verification output directory required");
    let ancestor = resolve(path);
    while (!existsSync(ancestor)) ancestor = dirname(ancestor);
    const actual = resolve(realpathSync(ancestor), relative(ancestor, resolve(path)));
    const child = relative(root, actual);
    if (!child || child.startsWith("..") || isAbsolute(child)) throw new Error("Unsafe verification output path");
  }
  return env;
}
