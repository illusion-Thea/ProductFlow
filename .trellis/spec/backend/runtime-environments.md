# Managed Local Runtime

## 1. Scope / Trigger

Changes to local launchers, configuration injection, DB/queue/storage ownership, logs, promotion, or task cleanup.
The user-approved scope is accidental misuse prevention under one Windows account. Existing real trial, reserved
production and unregistered historical instances are outside automatic management.

## 2. Signatures

- `scripts/environment.py --state-root <absolute-path> create <id> --code-root <task-worktree>`
- `prepare|migrate|start|stop|status|rebind <id>`; `start` never migrates.
- `merge-approved dev --approval <private-binding.json>`; `sync-merged` explicitly handles external merges.
- `adopt-develop --source <private-config> --code-root <approved-develop> --source-stopped-evidence <file>`
- `register-artifacts <id> --evidence <relative-path> --rebuildable <relative-path>`
- `cleanup <id> --deployment <verified-deployment.json>`

## 3. Contracts

- `runtime_env.configuration.child_environment` starts from a system allowlist, not `os.environ.copy()`.
  `PF_RUNTIME_CONTRACT`, role, environment ID, SHA, run and resource identities bind every child. Backend settings
  use `_env_file=None`; frontend gets no backend credentials and Vite has `envDir: false`.
- A dedicated mock PostgreSQL cluster has separate database/app/migrator roles per environment. Revoke PUBLIC
  CONNECT; app DML cannot modify schema or Alembic version. Redis has its own process, ACL and namespace; storage
  belongs to the registered owner. Identity errors fail closed before migration/start/deletion.
- Registration starts empty. Only explicit first-dev adoption may copy legacy `productflow_dev`; it verifies
  the current controlled merge receipt, stopped process births/ports, no clients/work, dump digest, restored row
  counts and storage hashes. Successful adoption records the same deployment evidence and cleanup as later updates.
- Login and settings-unlock values may match; the two session operations remain separate. A private state-root
  `access-defaults.json` may provide exactly `admin_access` and `settings_access` (trimmed strings, at least 8 characters).
  New registration and first adoption inherit these values. Missing defaults retain random generation; invalid defaults
  fail before provisioning. Database, Redis and session secrets stay separately generated. Existing instances require
  an explicit idle stop, compatible code, private credential update and restart; defaults never rotate them implicitly.
- The user-confirmed development baseline (2026-12-04) uses one shared access value for login and settings unlock,
  recorded only in private configuration. Preserve the existing login gate, explicit settings-unlock action and session
  checks. Gallery deployment does not change permissions or implicitly rotate credentials. Record credential compatibility
  (`5536aa1`) separately from gallery functionality (`5b91a64`) and migration repair (`917181f`). A configured default does
  not prove that existing instances have adopted it; record observed differences separately. This round adds no
  preproduction/production credential configuration. Establish credential isolation and authorization boundaries in a
  separate task if those environments are introduced. See [the recorded scope](../../../docs/agents/environment-isolation.md#当前开发访问基线).
- Public source is clean and pinned. Task previews may be dirty and log that fact. Installed control code and
  its interpreter live outside disposable worktrees. Preserve the previous interpreter during an update.
  `start` validates source identity even when reusing a live supervisor; changed HEAD/branch or dirty public code
  raises `Refused` without stopping or starting services. It never fetches or implicitly deploys a newer commit.
- Without `PF_RUNTIME_CONTRACT` or `M101_MANIFEST`, backend settings require an explicit process-level
  `APP_ENV=production` or `APP_ENV=test` before any dotenv read. Development/verification defaults fail closed.
  Pytest selects test configuration explicitly and ignores workspace dotenv. Compose supplies production mode itself; local `*-prod` recipes
  are retired. Vite serve, including preview, requires a runtime contract; production builds stay available.
- Development authorization covers new task mock resources. Promotion still needs current exact PR/head/base
  approval. Wait up to 600 seconds without disabling the old API; pin backup/migration; retain later updates.
  For separate remote freeze/PR rulesets, temporarily remove only develop from the shared freeze's explicit include
  list, retaining the other branches and active rule. GitHub rejects identical patterns in include and exclude. Restore
  freeze first and verify every ruleset, including failure paths; main/release remain frozen throughout.
  Back up before reviewed compatible, non-destructive migrations. Restore old code only on known-compatible
  schema; never automatically restore a database backup.
- Stop HTTP admission gracefully, recheck durable work, and restore API if submission raced the initial idle
  check. Keep workers alive on busy/timeout. Windows ownership uses PID plus native creation time and Job Objects.
- One supervisor writer captures stdout/stderr and application logs per service/run, 10 MiB plus five backups,
  at most 14 days. Preserve correlation, remove secrets/payloads and exception values. Reports/backups are separate.
- Successful containing develop deployment permits cleanup of merged clean task resources and local/remote branches.
  Inspect tracked/staged/untracked/ignored content, links, empty directories, index flags and other references.
  Copy/hash evidence first; save a verified Git bundle/index/refs. Delete remote refs with an exact SHA lease.
  Unknown ownership/files or partial cleanup failure stop automation and retain recovery records.

## 4. Validation & Error Matrix

| Condition | Behavior |
| --- | --- |
| Ambient DB/provider/VITE variables or workspace dotenv | Not inherited/read by managed children |
| Wrong role, source SHA, port, DB marker or storage | Refuse; no fallback environment |
| Repeated start after source drift while supervisor is alive | Refuse; retain the running services |
| Unregistered development/verification or Vite preview | Reject before dotenv/server startup |
| Enabled real provider in managed DB | Refuse; no paid fallback or silent config rewrite |
| Busy work / unknown outcome / local recovery decision | Keep old service, bounded wait then report |
| Missing/incompatible/destructive migration evidence | Stop before public migration |
| Failed update with compatible schema | Try previous code; preserve current DB |
| Unknown ignored draft / post-merge commit / remote advance | Preserve worktree/branch; do not force-delete |
| Interrupted provision/deletion or stale lock | Retain explicit state/evidence for inspection |

## 5. Good / Base / Bad Cases

- Good: two task APIs complete mock requests through separate real Redis instances and cannot connect to each other's DB.
- Base: a code-only approved PR updates dev without a schema change and records startup checks before cleanup.
- Bad: selecting `.env.dev` because its filename looks safe, reusing an unregistered worker, or restoring an old DB
  to recover a failed application startup.

## 6. Tests Required

- `tests/runtime_env`: injection boundaries, source/resource drift, signatures and merge tree/parent binding,
  migration evidence, backup ordering, busy stop, freeze restoration and actual Git cleanup with retained evidence.
- `backend/tests/test_managed_runtime.py`: no dotenv fallback, mismatch rejection, mock-only providers and logging.
  Include missing-contract rejection before dotenv loading and explicit offline-test/Compose configuration.
- `tests/runtime_env/test_contracts.py`: live-instance reuse validates real Git HEAD, branch and public dirty state;
  unchanged repeated start leaves the same run active without restarting dependencies.
- `web/verification.config.test.mjs`: frontend credential/proxy/source/cache validation.
- Opt-in `tests/runtime_env/native_probe.py`: new PostgreSQL/Redis fixtures, cross-DB/DDL/ACL denials, concurrent
  mock completion, busy stop, dump restore/count/hash checks and owned process shutdown. No real model calls.
- Run full backend, frontend and governance gates; validate the actual PR merge view without merging develop into task.

## 7. Wrong vs Correct

Wrong: source an environment file, inherit the terminal environment, kill by port, then migrate at every startup.

Correct: load a registered owner, construct each child's variables explicitly, validate resources and code,
request an owned graceful stop, and run a separate approved migration operation.

Windows note: `pg_ctl start` can leave inherited PIPE handles open in postmaster after pg_ctl exits. Use the owned
startup log plus DEVNULL control handles; verify cluster system ID/data directory after startup. Redis/MSYS receives
`redis.conf` relative to its own registered directory to avoid backslash/drive-path reinterpretation.

## Standalone trial restart fixes

### Scope / trigger
The existing `real_model_test` manager and sidebar task S0/S1/S2 scripts use
`scripts/real_model_test/restart_tools.py`. These checks constrain restart tools only; business permissions, uploads,
downloads, model quotas and generation/revision admission remain unchanged.

### Signatures
`install_restart_tools.py --root <standalone-run> --backup <new-evidence-directory>` patches the existing manager and
retains its previous control file; it does not restart services. `validate_source(code, sha, digest=None)` validates Git
or frozen source. `recovering_restart(manager, evidence)` compensates shutdown errors; `Restart.stop` records per-role
progress, `Restart.activation` compensates an interrupted control-file switch, and `resume_services` starts missing roles.
Local S0/S1/S2 entrypoints retain their existing commands and expose `resume` for partial-stop recovery.

### Contracts
Use explicit exceptions for source and manager checks, including installed manager upgrades. Run preflight
tests under both normal Python and `python -O` and verify that invalid inputs stop zero processes.
Use the same manager check for preflight and start. Match the manifest's `source_sha` and `code_root` to `SHA`
and `CODE` before entering the stop sequence.
Before shutdown, validate current and candidate frozen file inventory, hashes/base/build, manager identity and web
launcher syntax. Git checks compare against HEAD (both staged and unstaged) and scan loadable roots for untracked inputs,
including ignored source. Generated `__pycache__` is excluded. Keep frozen application files immutable.
Process records use PID plus creation time; preserve discovered child identities before stopping Windows launcher trees.
Exited process handles and reused PIDs do not count as the original service. A surviving owned child prevents duplicate
worker startup. Each completed launch is recorded atomically; a failed role does not prevent other missing roles starting.
If work arrives after the initial idle check, restore stopped entrypoints and retain workers/accepted work. Recovery
never resets a database, retries a model, changes quotas, or requires old business hashes to remain unchanged. A failed
restart remains an error even if availability recovery succeeded. Persistent external startup errors retain recoverable
records and live roles; a subsequent `resume` only fills the missing roles.

### Validation / error matrix
| Condition | Tool behavior |
| --- | --- |
| Staged/untracked source, corrupted or incomplete frozen package | Reject before stopping any service |
| Accepted work races entrypoint shutdown | Abort restart, restore entrypoints, retain worker identities and work |
| Stop/post-stop validation/startup exception | Attempt missing-role recovery, retain original error and progress |
| Partial control-file switch | Restore control files; never restore DB/storage snapshots |
| Original PID reused / process exits during query | Treat original as gone; never stop unrelated replacement |
| Some roles or owned children still live | Reuse them; launch only absent services |

### Good / base / bad cases
Good: entrypoints recover after a submission race while the original worker keeps its accepted task.
Base: an idle same-version restart retains all rows/files and adds no model calls.
Bad: requiring all old PIDs to disappear before resume, or rolling back business state to satisfy a pre-restart hash.

### Tests required
`tests/real_model_test/test_restart_tools.py` covers failure compensation, repeated/partial start, source variants, PID
reuse, query-time exit, retained child identity, control-file compensation and a real disposable process. Task-local
adapter tests exercise the actual S0/S1/S2 functions without connecting to live services or providers. Validate normal
restart separately on the intended instance, retaining source, old/new process identities and ledger/file evidence.

### Wrong versus correct
Wrong: stop web/API, assert idle, then exit with no compensation. Correct: preflight first, persist owned process trees,
and restore missing services on exceptions without stopping the workers that were deliberately retained.

## Dedicated Redis worker recovery ACL

Dramatiq's dead-worker acknowledgement cleanup executes `KEYS` inside its dispatch Lua script. The dedicated runtime
Redis app ACL retains namespace patterns and `-@dangerous`, with only `+keys` restored for this recovery path. The
instance contains one registered environment; key-value reads outside its namespace remain denied. Do not grant
FLUSHDB, FLUSHALL, CONFIG or SHUTDOWN to the app. `ensure_redis_worker_acl` upgrades only the exact original ACL while
the caller holds operation/service locks and has verified stopped registered resources; unexpected rules are refused.
Exercise a real child-process crash and Redis duplicate delivery: restarting Python Worker objects alone misses this
maintenance path. `tests/runtime_env/test_contracts.py` covers safe, repeatable ACL upgrades and path/rule rejection.
