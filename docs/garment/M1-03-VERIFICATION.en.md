# M1-03 single-slot mask editing and synthetic verification

[中文](M1-03-VERIFICATION.md). Based on the M1-02 handoff at `efa87e6`, this slice edits a selected slot's text-free base, stores an independent base version, and recomposes its existing text using M1-02. The [PRD](PRD.md) and [technical design](TECH_DESIGN.md) remain authoritative.

## Behavior

On 2026-11-30 the user scoped current development and acceptance to desktop. Mobile layouts, physical devices and touch
editing are not delivery requirements. Existing M1-01/M1-02 regression scripts remain intact.

Select a slot and historical composite in the existing composition panel. The mask editor displays its normalized text-free base. Drag a rectangle or adjust its coordinates, enter the edit instruction, and save/check the mask. Preparation makes no model request. Explicit confirmation binds the saved input hash and task row version. Editing the draft clears the selected mask; saved or recovered masks require explicit selection.

The server handles EXIF 1–8, actual raster dimensions, contain scaling and letterboxing. It normalizes the base and mask to PNG without orientation metadata. Alpha 0 means edit and 255 means protect. API callers can supply a same-size RGBA PNG in the original source coordinate system; the source orientation is applied exactly once to both. Soft alpha, empty/full selections, out-of-bounds rectangles, invalid formats/dimensions/orientation, multiple frames and oversized inputs are rejected. Current bounds are 25 MB and 16 million pixels; verification dimensions are `test_only`.

Confirmation admits one `image/revision` operation for the selected slot. The selected base is the first image input, with the original product evidence retained. Promotional copy and local composition configuration are excluded from the model input. Only `mock/stub` is enabled. Actual image requests share the experiment's existing limit of 12; automatic paid retries remain disabled.

The result is an independent base artifact. Composition reuses the exact `TextLayerVersion` and `LayoutVersion`, font, template and parameters of the selected parent. Existing composites and first-attempt identities remain unchanged. Output PNG/orientation/size are checked; a report measures changed RGBA pixels inside and outside the mask. Synthetic zero outside differences do not establish real-model fidelity. Each version's preview and download use the same immutable file.

Cancellation prevents further requests and composition. A late base is retained in history. Unknown outcomes never resend automatically; closing a wait preserves the unknown call and costs, and explicit retry requires duplicate-charge acknowledgement and new quota. Local composition/storage recovery follows M1-02 deadlines, continues the same Attempt, or creates a local repair after explicit closure without a model call.

409/422 and uncertain responses preserve user input. Recovering an earlier preparation does not overwrite newer text. Running work polls lightweight status; new artifacts or completion refresh details without changing the selected historical preview.

## Implementation and migration

- `application/mask_edit.py`, mask schemas/routes: preparation, confirmation, source ownership, idempotency and optimistic concurrency.
- `infrastructure/image/masks.py`: orientation, coordinates, alpha, immutable file hashes and pixel comparison.
- `execution/legacy_inputs.py`, `model_gateway.py`, `composition/execution.py`: filtered synthetic request, independent result and exact-layer recomposition using existing receipts/recovery.
- `MaskEditor.tsx`, `maskSelection.ts`, centralized API and DTOs: integrated selection/confirmation/history UI, following the current Chinese UI baseline.
- Migration `20261130_0036`: immutable `mask_assets` on the existing Base; restricted source ownership and a cross-base parent exception proven by the accepted mask operation. Ordinary text drafts still require the same base. Downgrade is refused.

The 0035→0036 fixture verifies every old table and file hash, including a layered composite and ledger. Old records are not backfilled. The M1-02 migration fixture stays pinned to 0035; full migration fixtures resolve the actual Alembic head.

## Isolated verification

Only `D:/Code/ProductFlow/.local/worktrees/m1-03` is writable. Run `m103-mask-01`, environment `m1-01:m103-mask-01:a4f60b22-d527-4086-9f30-f958dad2c117`, owns ports **39700–39704** for PostgreSQL, Redis, API, Web and CDP. It has separate databases/roles, Redis markers/queues, cookies, storage, temporary files and caches. Shared tools are read-only; credentials, fonts and generated evidence are excluded from Git.

Locked dependencies were installed offline. Existing Hatch editable packaging rejects `readme = "../README.md"`; `uv sync --directory backend --extra dev --frozen --offline --no-install-project` therefore installs locked dependencies, while the verification runner sets this tree's `PYTHONPATH`. Frontend checks use the runner's fixed Node/pnpm tools and local caches.

New runs register `mask_migration`; existing runs must add it using `add-fixture --fixture-suffix mask_migration`, never reset an initialized database. Follow [M1-01](M1-01-VERIFICATION.en.md) setup, migration, seed and frontend preparation, then run the commands in the [Chinese guide](M1-03-VERIFICATION.md#隔离环境与复现). Integration tests own the worker lifecycle. Start the API/delivery only after they finish. Run M1-01 with delivery paused, then resume delivery, run `m102-ui`, followed by `m103-ui` and `stop`.

M1-03's browser test reuses the task and ten original composites recorded by M1-02 and adds one mask request. Use a new run for a complete replay; do not reset quotas or evidence. Both later browser flows use M1-02's outer Windows Job supervisor and delivery handshake, and wait for their process tree to exit. Do not start another Vite server concurrently.

## Acceptance evidence

Final combined checks passed on 2026-11-30: **400 backend**, **126 isolated PostgreSQL/Redis**, **173 frontend** tests,
Ruff, frontend lint and TypeScript/Vite build; **9/10/7** browser cases for M1-01/M1-02/M1-03 respectively.
Evidence lives under `.local/verification/m1-01/m103-mask-01/evidence/`. `commands.jsonl` points to retained success/failure
logs; `stub-requests.jsonl` records actual synthetic transport invocations. Exact final log names are in the Chinese guide.

M1-03 browser evidence is `m103-ui-1796008303219` (`command-1796008302-1bee53.log`). Total ModelCalls moved from 11 to 12
(including the original text request), image quota from 10 to 11. Text/layout IDs were reused; 57,780 pixels changed inside
the mask and zero outside in the 900×1600 synthetic fixture. Three pending status polls spanned 2,136 ms. Existing history,
selection and bounded detail refresh were asserted; actual new/old browser downloads matched their hashes. Screenshots and
the downloaded composite were visually inspected. The initial failed browser evidence remains in `m103-ui-1796007505571`.

Migration preserved all 40 previous tables and two base/composite files. After stopping the run, all 260 recorded PID/creation
identities had exited and all five ports 39700–39704 could be rebound exclusively (`final-cleanup.json`). Data and evidence
remain. Only the verified local API was restarted for the recovery fix; 253 source hashes were unchanged during the final browser run.

Protection snapshots cover the interval from combined-regression start to cleanup. M1-01's 581 and M1-02's 619 files and both
HEAD/status values were unchanged. In the original workspace, 17 of 486 registered files had concurrent documentation/spec
changes, with unchanged HEAD and changed status. These were recorded read-only, preserved and excluded from this commit;
the original workspace is not claimed to have remained unchanged (`protected-files-review.json`).

| ID | Coverage | Evidence |
| --- | --- | --- |
| M01 | EXIF1–8, contain coordinates, PNG/RGBA and validation | `test_mask_inputs.py` |
| M02 | Selected slot, original evidence, no copy sent, all old hashes retained | `test_mask_edit.py`, `mask-isolation-*.json` |
| M03 | Same text/layout IDs, separate base/composite, preview/download bytes, pixel comparison | Integration tests and actual browser download SHA |
| M04 | Unknown response, no resend, explicit retry, original ledger retained | Mask unknown integration case |
| M05 | Concurrent confirmation, two Redis workers, duplicate delivery, ready-slot editing and cancellation | Mask integration cases |
| M06 | Shared 12-request quota and zero-call preparation/composition/recovery | Independent call/transport evidence |
| M07 | Finite local deadline, same-Attempt continuation, ended local repair | Mask and existing M1-02 compose/store failure tests |
| M08 | Old tables/files, immutable source ownership and historical download | `test_mask_migration.py`, `mask-migration.json`, browser |
| M09 | Real pointer selection, 409/422/uncertain recovery, polling/history, desktop light/dark | `m103_ui_regression.mjs` screenshots and reports |
| M10 | Complete backend, PG/Redis, frontend and M1-01/02/03 browsers; owned cleanup | Command logs and final isolation reports |

The first combined run exposed old hard-coded head assertions and an unstable tie between ten version-1 composites. Migration assertions now resolve the current head; history queries add creation time and ID without weakening content-preservation assertions. The cancellation test also exposed a completed late storage leaving an operation running; the cancelled operation now terminates while preserving the late artifact and call accounting. Failed logs remain available.

The first M1-03 browser run exposed a missing `mask` scope in the common submission lookup/resolve contracts. Both contracts
now register prepare/confirm, with separate integration cases for lost commit acknowledgement, same-key replay and rejection
of a late original request after digest-only closure. The failed browser evidence is retained.

Real models, product fidelity, real outside-mask stability, production dimensions, adoption/R0, production authorization/retention/capacity/recovery and M2 remain deferred. This slice makes no real model calls and publishes nothing.
