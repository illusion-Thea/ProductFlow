# M1 integration verification

## Scope

This record covers the 2026-11-30 repair candidates combining M1-01 recovery,
M1-02 local composition and, in a separate stage, M1-03 mask editing. Acceptance
targets desktop browsers with Chinese UI. Copy remains independently selectable
in Chinese, Malay, Indonesian and Filipino. No real provider requests or
production deployment are part of this verification.

## Stage B: M1-02 and M1-01 recovery

Candidate branch: `fix/m1-02-integrate-develop`.
Source parents: M1-02 `d4b05df51f83dfd3d49ef56b5a878d1d3a3ad7b3` and develop
`508bd789d53eb78b8f2fb07c0a42c232047da34e`.
Isolated run: `m102-integrate-01`, created in its own candidate worktree.
PostgreSQL roles/databases, Redis marker, queues, storage, cookies, cache and
process identities passed the existing runner's isolation checks.

| Check | Observed result |
| --- | --- |
| Backend Ruff and verification scripts | Passed |
| Backend unit suite | 379 passed |
| PostgreSQL/Redis integration suite | 116 passed |
| Frontend lint | Passed |
| Frontend Vitest | 172 passed, 24 files |
| Strict TypeScript and Vite build | Passed |
| M1-01 desktop browser regression | 11 passed |
| M1-02 desktop browser regression | 14 passed |
| Migration history | Unique terminal head 0035; legacy rows and file hashes preserved |
| Local composition model-call delta | Zero; existing 11 stub calls and 10 image reservations unchanged |
| Browser download | Matches the selected composite's bytes and SHA-256 |

The eight merge conflict files were resolved additively, retaining all original
submission roots and fixtures plus composition. Automatic merge duplicates were
removed. New template loading/error/empty/retry states block new template-dependent
work without preventing existing previews, saved-draft edits, cancellation or
explicit original-intent recovery. A stalled catalog refresh does not keep a
successful save pending. Recovery after reload preserves newer unsaved input and
uses the captured original key; digest-only resolution never submits a new task.

Commands follow [M1-01 verification](M1-01-VERIFICATION.md) and the candidate
`scripts/verify_m101.py` runner. Use `run --mode unit` for Ruff, pytest unit tests
and frontend gates, `run --mode integration` for PostgreSQL tests, paused delivery
for `scripts/m101_ui_regression.mjs`, and `m102-ui` for local-composition browser
checks. The Node and Python executables are workstation-local, outside the source
contract. The browser uses desktop light and resized 1100×900 dark layouts.

Evidence retained under the candidate's ignored
`.local/verification/m1-01/m102-integrate-01/evidence/`:

- `commands.jsonl` and command logs preserve all pass/fail attempts.
- `ui-fixed-1796024233615/results.json` and screenshots: M1-01 desktop cases.
- `m102-ui-1796024404121/results.json`, `model-call-delta.json`,
  `lightweight-polling.json` and screenshots: final M1-02 cases.
- The first M1-02 browser run's failed reload check is retained. Its new creation
  scenario produced a later draft and interfered with an existing scenario's
  fixture. Reordering independent scenarios preserved the original assertion;
  no database reset or product behavior change was used to make it pass.
- Earlier contract-test expectation failures are retained; complete receipt
  metadata was verified rather than changing the production response contract.

These stub results do not prove real-model fidelity, formal first-round 7/10,
production capacity or off-host recovery. The original feature branches and
main/test/production commits remain unchanged by candidate verification.

## Stage C

Candidate branch: `fix/m1-03-integrate-composition`, based on fixed M1-03
`7584b4b31527ee2b4adfc13cd00413e73d59c7f5`, merging verified B candidate
`eb3ed34613954d315c72e7ab47b2ba5d105be744`. Four conflict files were approved and
resolved additively. Retained mask APIs, scope validation, fixtures and UI while
preserving B's template/recovery behavior. The full migration graph is dynamically
resolved and independently required to have exactly the terminal head 0036.

New isolated run `m103-integrate-01` passed:

| Check | Observed result |
| --- | --- |
| Backend Ruff and verification scripts | Passed |
| Backend unit suite | 400 passed |
| PostgreSQL/Redis integration suite | 127 passed |
| Frontend lint, strict TypeScript and Vite build | Passed |
| Frontend Vitest | 174 passed |
| M1-01 / M1-02 / M1-03 desktop browser | 11 / 14 / 7 passed |
| 0035 → 0036 preservation | All 40 pre-existing table hashes and two file hashes unchanged |
| Local composition | Zero additional model requests |
| One confirmed mask edit | Model calls 11 → 12; image reservations 10 → 11 |
| Mask source/history | Original text/layout IDs and other historical composites preserved |
| New and historical downloads | Actual browser downloads matched their immutable SHA-256 |

Runtime checks used the candidate's source and 261 recorded runtime source hashes
remained unchanged across the browser chain. Evidence under this candidate's
`.local/verification/m1-01/m103-integrate-01/evidence/` includes
`ui-fixed-1796025373568`, `m102-ui-1796025443322`, and `m103-ui-1796025477387`.
The last directory contains `mask-evidence.json`, including request counts,
retained layer IDs, full history comparison and three actual pending status polls.
The first browser invocation encountered an API startup connection refusal before
business cases; that log is retained. The rerun followed an exact environment-ID
and stub-only readiness check. No data reset or product change was used.

All checks above are local runner evidence. This repository has no configured
GitHub Actions check for these candidates; a PR's empty Checks tab is not an
independent CI pass. Source review and branch promotion are separate from testing.

## Original working changes

The original main workspace had 20 modified tracked files and three untracked
garment documents. Their complete bytes, hashes and binary patch were backed up
before integration. Each change was reviewed against the candidates:

- Provider `images_provider.py` and tests in `test_image_sessions.py` and
  `test_provider_payloads.py`: effective GPT Image model handling already includes
  the original response-format change. Retained newer single-request/no-implicit-
  retry safeguards rather than replacing them with older full working files.
- Backend database/error/DAG/quality specs and frontend DAG/state/type specs:
  original extension requirements already included; retained later execution,
  composition, recovery and desktop/Chinese-only contracts.
- Both README files and Chinese/English architecture, PRD and roadmap documents,
  plus `docs/agents/issue-tracker.md`: original intended changes already included.
- The three formerly untracked `docs/garment/DEVELOPMENT.md`, `PRD.md` and
  `TECH_DESIGN.md` are tracked in this candidate. Retained the accurate description
  of workstation-local startup scripts rather than an invalid repository link.
- `AGENTS.md`: separately integrated the latest 2026-11-30 application-wide
  Chinese-only UI wording, desktop resizing/mouse/keyboard acceptance, and four
  independent image-copy languages. Shared dictionaries remain for legacy labels.

This last integration changes documentation only; runtime source remains exactly
the version verified above. Main's original working files are retained until
remote develop is verified to contain the final candidate. Cleaning that workspace
does not advance the main, test or production commits.

## Synthetic desktop screenshots

These show only generated verification fixtures, with no private product images.

![Template outage preserves new draft and recovered-task link](verification/template-recovery-desktop.png)

![Local composition editor in resized desktop dark theme](verification/composition-desktop-dark.png)

![Mask editor in desktop dark theme](verification/mask-desktop-dark.png)
