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

M1-03 inheritance and its independent run are pending. Stage B evidence alone
does not establish mask-edit acceptance for the combined candidate.
